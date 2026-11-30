# -*- coding: utf-8 -*-
"""账本规则 / Ledger rules —— 纯函数，不碰数据库、不碰网络。

这里放的是"账本本身的对错规则"，不是 IO：

* :func:`rebuild_holdings` —— 从交易流水重算持仓投影。
* :func:`cash_balances` —— 从交易流水重算各币种现金余额。
* :func:`detect_reconciliation_gaps` —— 投影与流水对不上的地方。

三条纪律
--------
1. **持仓是投影，不是事实来源。** 事实来源永远是交易流水。
2. **冲正必须成对。** 冲正引用 ``reverses_id``，且**必须晚于原记录** ——
   否则"冲正一个还没发生的交易"无从谈起，直接报错。
3. **账户间转账不是收入也不是支出。** 家庭总资产不因转账改变。
4. **冲正要撤干净，而且只撤一次。** 原记录还生效 → 冲正把它撤回去；
   原记录已经是 REVERSED/VOID（当初就没生效）→ 冲正**没有东西可撤**。
   持仓与现金两边遵守同一条规则，不许一边撤一边不撤。
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from ...core.errors import ValidationError
from ..holdings.models import Holding
from ..transactions.models import (
    STATUS_POSTED,
    TX_ADJUSTMENT,
    TX_BUY,
    TX_DIVIDEND,
    TX_FEE,
    TX_INTEREST,
    TX_SELL,
    TX_SPLIT,
    TX_TRANSFER,
    Transaction,
)

__all__ = [
    "PositionState",
    "rebuild_holdings",
    "cash_balances",
    "detect_reconciliation_gaps",
    "HoldingGap",
]

#: 一笔买入/卖出对**总成本**的影响方向。
_COST_IN = Decimal(1)
_COST_OUT = Decimal(-1)


@dataclass
class PositionState:
    """某个 (资产, 账户) 的持仓累计状态。"""

    asset_id: str
    account_id: str
    currency: str
    quantity: Decimal = Decimal(0)
    cost_basis: Decimal = Decimal(0)
    realized_pnl: Decimal = Decimal(0)

    @property
    def average_cost(self) -> Optional[Decimal]:
        """平均成本。数量为 0 时没有意义，返回 ``None``（不是 0）。"""
        if self.quantity == 0:
            return None
        return self.cost_basis / self.quantity

    def to_holding(self, household_id: str, as_of_date=None) -> Holding:
        return Holding(
            id="%s:%s:%s" % (household_id, self.asset_id, self.account_id),
            household_id=household_id,
            asset_id=self.asset_id,
            account_id=self.account_id,
            quantity=self.quantity,
            currency=self.currency,
            average_cost=self.average_cost,
            as_of_date=as_of_date,
        )


@dataclass
class HoldingGap:
    """投影与流水对不上的一处。"""

    asset_id: str
    account_id: str
    projected_quantity: Decimal
    expected_quantity: Decimal
    detail: str = ""

    @property
    def difference(self) -> Decimal:
        return self.projected_quantity - self.expected_quantity


def _key(tx: Transaction) -> Tuple[str, str]:
    return (tx.asset_id, tx.account_id or "")


def _apply_buy(state: PositionState, tx: Transaction) -> None:
    qty = tx.quantity or Decimal(0)
    price = tx.unit_price if tx.unit_price is not None else Decimal(0)
    state.quantity += qty
    state.cost_basis += qty * price + (tx.fee or Decimal(0))


def _apply_sell(state: PositionState, tx: Transaction) -> None:
    qty = tx.quantity or Decimal(0)
    price = tx.unit_price if tx.unit_price is not None else Decimal(0)
    avg = state.average_cost
    if avg is None:
        # 没有持仓却卖出 → 账本已经错了。不静默接受，直接报错。
        raise ValidationError(
            "卖出数量超过持仓：asset=%s account=%s 卖出 %s"
            % (tx.asset_id, tx.account_id, qty)
        )
    if qty > state.quantity:
        raise ValidationError(
            "卖出数量超过持仓：asset=%s account=%s 卖出 %s，持仓只有 %s"
            % (tx.asset_id, tx.account_id, qty, state.quantity)
        )
    state.quantity -= qty
    state.cost_basis -= avg * qty
    state.realized_pnl += (price - avg) * qty - (tx.fee or Decimal(0))
    if state.quantity == 0:
        state.cost_basis = Decimal(0)


def _apply_split(state: PositionState, tx: Transaction) -> None:
    """拆股：数量按比例变多，**总成本不变**。

    1:2 拆股后每股成本减半（1000 股 × 4 元 → 2000 股 × 2 元），
    但总成本还是 4000 —— 拆股不会让你变富也不会让你变穷。
    """
    ratio = tx.split_ratio
    if ratio is None:
        raise ValidationError("SPLIT 交易缺少 split_ratio：%s" % tx.id)
    state.quantity *= ratio


def rebuild_holdings(
    transactions: Sequence[Transaction],
    household_id: Optional[str] = None,
) -> Dict[Tuple[str, str], PositionState]:
    """从交易流水重算持仓投影。

    参数
    ----
    transactions:
        交易流水（**顺序无关**：内部按 ``(transaction_date, id)`` 排序）。
    household_id:
        只有一个家庭时不用传；传了会校验每笔交易都属于这个家庭。

    返回
    ----
    ``{(asset_id, account_id): PositionState}``。

    键只在**有交易触及**该 (资产, 账户) 时出现；数量可能是 0（买完又冲正）。
    从来没有过持仓的键**不出现** —— 调用方写回时通常跳过数量为 0 的。
    """
    ordered = sorted(transactions, key=lambda t: (t.transaction_date, t.id))
    states: Dict[Tuple[str, str], PositionState] = {}
    by_id: Dict[str, Transaction] = {t.id: t for t in ordered}
    applied: Dict[str, Transaction] = {}
    seen: set = set()

    for tx in ordered:
        if household_id is not None and tx.household_id != household_id:
            raise ValidationError(
                "交易 %s 不属于家庭 %s" % (tx.id, household_id)
            )
        if tx.transaction_type == TX_ADJUSTMENT and tx.reverses_id:
            original = by_id.get(tx.reverses_id)
            if original is None:
                raise ValidationError(
                    "冲正交易 %s 指向不存在的原交易 %s" % (tx.id, tx.reverses_id)
                )
            if tx.reverses_id not in seen:
                raise ValidationError(
                    "冲正交易 %s 必须晚于原交易 %s（日期或 id 顺序）"
                    % (tx.id, tx.reverses_id)
                )
            if tx.status == STATUS_POSTED and tx.reverses_id in applied:
                # 原交易**确实生效过**（原记录还是 POSTED），冲正要把它撤回去。
                _apply_reversal(_state_for(states, tx), tx, applied[tx.reverses_id])
            # 原记录自己已经是 REVERSED/VOID（当初就没生效）→ 冲正没有东西可撤，
            # 再撤一次就是凭空多减一份持仓。
            seen.add(tx.id)
            applied[tx.id] = tx
            continue
        seen.add(tx.id)
        if tx.status != STATUS_POSTED:
            # 已冲正/已作废的交易不参与重算。
            continue
        state = _state_for(states, tx)

        if tx.transaction_type == TX_BUY:
            _apply_buy(state, tx)
        elif tx.transaction_type == TX_SELL:
            _apply_sell(state, tx)
        elif tx.transaction_type == TX_SPLIT:
            _apply_split(state, tx)
        elif tx.transaction_type in (TX_DIVIDEND, TX_INTEREST, TX_FEE, TX_TRANSFER):
            # 这些不改变持仓数量；分红/利息的现金影响由 cash_balances 处理。
            pass
        applied[tx.id] = tx

    return states


def _state_for(
    states: Dict[Tuple[str, str], PositionState], tx: Transaction
) -> PositionState:
    """取出（或建立）这笔交易对应的 (资产, 账户) 状态。"""
    key = _key(tx)
    state = states.get(key)
    if state is None:
        state = PositionState(
            asset_id=tx.asset_id,
            account_id=tx.account_id or "",
            currency=tx.currency,
        )
        states[key] = state
    return state


def _apply_reversal(
    state: PositionState,
    reversal: Transaction,
    original: Transaction,
) -> None:
    """把原交易的持仓影响反向作用一次。"""
    if original.transaction_type == TX_BUY:
        qty = original.quantity or Decimal(0)
        price = original.unit_price if original.unit_price is not None else Decimal(0)
        if qty > state.quantity:
            raise ValidationError(
                "冲正买入 %s 时持仓不足：asset=%s account=%s"
                % (reversal.id, state.asset_id, state.account_id)
            )
        avg = state.average_cost
        state.quantity -= qty
        if avg is not None:
            state.cost_basis -= avg * qty
        else:
            state.cost_basis -= qty * price
        state.realized_pnl -= (original.fee or Decimal(0))
        if state.quantity == 0:
            state.cost_basis = Decimal(0)
    elif original.transaction_type == TX_SELL:
        qty = original.quantity or Decimal(0)
        price = original.unit_price if original.unit_price is not None else Decimal(0)
        avg = state.average_cost
        if avg is None:
            raise ValidationError(
                "冲正卖出 %s 时没有持仓可以恢复：asset=%s account=%s"
                % (reversal.id, state.asset_id, state.account_id)
            )
        state.quantity += qty
        state.cost_basis += avg * qty
        state.realized_pnl -= (price - avg) * qty
    elif original.transaction_type == TX_SPLIT:
        ratio = original.split_ratio
        if ratio is None:
            raise ValidationError("被冲正的 SPLIT 缺少 split_ratio：%s" % original.id)
        state.quantity /= ratio
    else:
        raise ValidationError(
            "不支持冲正这种交易：%s（类型 %s）"
            % (original.id, original.transaction_type)
        )


def cash_balances(transactions: Sequence[Transaction]) -> Dict[str, Decimal]:
    """从交易流水重算各币种现金余额。

    * ``TRANSFER`` 净额为零（账户间搬运），所以不计入。
    * 已冲正/已作废的交易不计入。
    * **冲正会撤销原交易的现金影响。** 原记录还是 POSTED 时，
      冲正交易把原记录的现金变动反向加回来；原记录自己已经是 REVERSED/VOID
      （当初就没生效）时，冲正没有东西可撤。
    """
    ordered = sorted(transactions, key=lambda t: (t.transaction_date, t.id))
    by_id = {t.id: t for t in ordered}
    applied: set = set()
    seen: set = set()
    balances: Dict[str, Decimal] = {}

    def _apply(currency: str, delta: Decimal) -> None:
        if delta == 0:
            return
        balances[currency] = balances.get(currency, Decimal(0)) + delta

    for tx in ordered:
        if tx.transaction_type == TX_ADJUSTMENT and tx.reverses_id:
            original = by_id.get(tx.reverses_id)
            if original is None:
                raise ValidationError(
                    "冲正交易 %s 指向不存在的原交易 %s" % (tx.id, tx.reverses_id)
                )
            if tx.reverses_id not in seen:
                raise ValidationError(
                    "冲正交易 %s 必须晚于原交易 %s（日期或 id 顺序）"
                    % (tx.id, tx.reverses_id)
                )
            if tx.status == STATUS_POSTED and tx.reverses_id in applied:
                _apply(original.currency, -original.cash_delta)
            seen.add(tx.id)
            applied.add(tx.id)
            continue
        seen.add(tx.id)
        if tx.status != STATUS_POSTED:
            continue
        applied.add(tx.id)
        _apply(tx.currency, tx.cash_delta)
    return balances


def detect_reconciliation_gaps(
    projected: Iterable[Holding],
    expected: Iterable[Holding],
    tolerance: Decimal = Decimal("0.00000001"),
) -> List[HoldingGap]:
    """比对投影持仓与外部（券商/银行）对账单，返回差异清单。

    数量相等但平均成本不同**不算差异** —— 对账单通常不给成本。
    """
    proj = {(h.asset_id, h.account_id): h for h in projected}
    exp = {(h.asset_id, h.account_id): h for h in expected}
    gaps: List[HoldingGap] = []
    for key in sorted(set(proj) | set(exp)):
        p = proj.get(key)
        e = exp.get(key)
        pq = p.quantity if p is not None else Decimal(0)
        eq = e.quantity if e is not None else Decimal(0)
        if abs(pq - eq) > tolerance:
            gaps.append(
                HoldingGap(
                    asset_id=key[0],
                    account_id=key[1],
                    projected_quantity=pq,
                    expected_quantity=eq,
                    detail="系统算出 %s，对账单说 %s" % (pq, eq),
                )
            )
    return gaps
