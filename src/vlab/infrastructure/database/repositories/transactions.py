# -*- coding: utf-8 -*-
"""交易与现金流仓储 / Transaction and cash-flow repositories.

两条纪律在这里落地
------------------
1. **交易不可物理删除。** 本模块**没有** ``delete`` 方法；纠错走
   :meth:`TransactionRepository.mark_reversed` + 一条冲正交易。
2. **一笔交易只产生一次现金变动。** ``cash_flows`` 上有部分唯一索引
   （``source_reference WHERE source_type='transaction'``），
   :meth:`TransactionRepository.record_cash_flow` 撞索引时**返回 False**
   （跳过），而不是静默重复记账。
"""
from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from typing import List, Optional, Sequence, Tuple

from ....core.errors import ValidationError
from ....domains.transactions.models import (
    STATUS_POSTED,
    STATUS_REVERSED,
    CashFlow,
    Transaction,
)
from .base import (
    BaseRepository,
    date_from_text,
    date_to_text,
    datetime_from_text,
    datetime_to_text,
    decimal_from_text,
    decimal_to_text,
    utc_now,
)

__all__ = ["TransactionRepository", "CashFlowRepository"]


def _tx_from_row(row: sqlite3.Row) -> Transaction:
    return Transaction(
        id=row["id"],
        household_id=row["household_id"],
        asset_id=row["asset_id"],
        transaction_type=row["transaction_type"],
        transaction_date=date_from_text(row["transaction_date"]),  # type: ignore[arg-type]
        valid_at=date_from_text(row["valid_at"]),  # type: ignore[arg-type]
        amount=decimal_from_text(row["amount"]) or Decimal(0),
        currency=row["currency"],
        account_id=row["account_id"],
        quantity=decimal_from_text(row["quantity"]),
        unit_price=decimal_from_text(row["unit_price"]),
        fee=decimal_from_text(row["fee"]) or Decimal(0),
        fx_rate=decimal_from_text(row["fx_rate"]),
        fx_rate_date=date_from_text(row["fx_rate_date"]),
        external_reference=row["external_reference"],
        status=row["status"],
        reverses_id=row["reverses_id"],
        split_ratio=decimal_from_text(row["split_ratio"]),
        notes=row["notes"],
        created_at=datetime_from_text(row["created_at"]),
    )


class TransactionRepository(BaseRepository):
    table = "transactions"

    def save(self, transaction: Transaction) -> None:
        self._upsert(
            "transactions",
            {
                "id": transaction.id,
                "household_id": transaction.household_id,
                "asset_id": transaction.asset_id,
                "account_id": transaction.account_id,
                "transaction_type": transaction.transaction_type,
                "transaction_date": date_to_text(transaction.transaction_date),
                "valid_at": date_to_text(transaction.valid_at),
                "quantity": decimal_to_text(transaction.quantity),
                "unit_price": decimal_to_text(transaction.unit_price),
                "amount": decimal_to_text(transaction.amount),
                "currency": transaction.currency,
                "fee": decimal_to_text(transaction.fee),
                "fx_rate": decimal_to_text(transaction.fx_rate),
                "fx_rate_date": date_to_text(transaction.fx_rate_date),
                "external_reference": transaction.external_reference,
                "status": transaction.status,
                "reverses_id": transaction.reverses_id,
                "split_ratio": decimal_to_text(transaction.split_ratio),
                "notes": transaction.notes,
                "created_at": datetime_to_text(transaction.created_at or utc_now()),
            },
        )

    def get(self, transaction_id: str) -> Optional[Transaction]:
        row = self._query_one("SELECT * FROM transactions WHERE id = ?", (transaction_id,))
        return _tx_from_row(row) if row else None

    def list_by_household(self, household_id: str) -> List[Transaction]:
        rows = self._query_all(
            "SELECT * FROM transactions WHERE household_id = ?"
            " ORDER BY transaction_date, id",
            (household_id,),
        )
        return [_tx_from_row(r) for r in rows]

    def list_by_asset(self, asset_id: str) -> List[Transaction]:
        rows = self._query_all(
            "SELECT * FROM transactions WHERE asset_id = ? ORDER BY transaction_date, id",
            (asset_id,),
        )
        return [_tx_from_row(r) for r in rows]

    def list_between(
        self, household_id: str, start: date, end: date
    ) -> List[Transaction]:
        rows = self._query_all(
            "SELECT * FROM transactions WHERE household_id = ?"
            " AND transaction_date >= ? AND transaction_date <= ?"
            " ORDER BY transaction_date, id",
            (household_id, date_to_text(start), date_to_text(end)),
        )
        return [_tx_from_row(r) for r in rows]

    def mark_reversed(self, transaction_id: str) -> None:
        """把一笔交易标记为已冲正（不删行）。"""
        self._execute(
            "UPDATE transactions SET status = ? WHERE id = ?",
            (STATUS_REVERSED, transaction_id),
        )

    def mark_posted(self, transaction_id: str) -> None:
        self._execute(
            "UPDATE transactions SET status = ? WHERE id = ?", (STATUS_POSTED, transaction_id)
        )

    def record_cash_flow(self, flow: CashFlow) -> bool:
        """记一笔现金流。返回**是否真的记进去了**。

        撞上"同一交易只允许一条现金流水"的唯一索引时返回 ``False`` ——
        这是**正常的去重路径**，不是错误。
        """
        try:
            self._insert(
                "cash_flows",
                {
                    "id": flow.id,
                    "household_id": flow.household_id,
                    "asset_id": flow.asset_id,
                    "account_id": flow.account_id,
                    "flow_type": flow.flow_type,
                    "flow_date": date_to_text(flow.flow_date),
                    "valid_at": date_to_text(flow.valid_at),
                    "amount": decimal_to_text(flow.amount),
                    "currency": flow.currency,
                    "source_type": flow.source_type,
                    "source_reference": flow.source_reference,
                    "recorded_at": datetime_to_text(flow.recorded_at or utc_now()),
                    "notes": flow.notes,
                },
            )
        except sqlite3.IntegrityError:
            return False
        return True

    def count(self, household_id: str) -> int:
        return self._count(
            "SELECT COUNT(*) FROM transactions WHERE household_id = ?", (household_id,)
        )


class CashFlowRepository(BaseRepository):
    table = "cash_flows"

    def save(self, flow: CashFlow) -> None:
        self._upsert(
            "cash_flows",
            {
                "id": flow.id,
                "household_id": flow.household_id,
                "asset_id": flow.asset_id,
                "account_id": flow.account_id,
                "flow_type": flow.flow_type,
                "flow_date": date_to_text(flow.flow_date),
                "valid_at": date_to_text(flow.valid_at),
                "amount": decimal_to_text(flow.amount),
                "currency": flow.currency,
                "source_type": flow.source_type,
                "source_reference": flow.source_reference,
                "recorded_at": datetime_to_text(flow.recorded_at or utc_now()),
                "notes": flow.notes,
            },
        )

    def get(self, flow_id: str) -> Optional[CashFlow]:
        row = self._query_one("SELECT * FROM cash_flows WHERE id = ?", (flow_id,))
        return self._from_row(row) if row else None

    def list_by_household(
        self, household_id: str, start: Optional[date] = None, end: Optional[date] = None
    ) -> List[CashFlow]:
        sql = "SELECT * FROM cash_flows WHERE household_id = ?"
        params: List[object] = [household_id]
        if start is not None:
            sql += " AND flow_date >= ?"
            params.append(date_to_text(start))
        if end is not None:
            sql += " AND flow_date <= ?"
            params.append(date_to_text(end))
        sql += " ORDER BY flow_date, id"
        return [self._from_row(r) for r in self._query_all(sql, params)]

    def list_by_source_reference(self, source_reference: str) -> List[CashFlow]:
        rows = self._query_all(
            "SELECT * FROM cash_flows WHERE source_reference = ?", (source_reference,)
        )
        return [self._from_row(r) for r in rows]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> CashFlow:
        return CashFlow(
            id=row["id"],
            household_id=row["household_id"],
            flow_type=row["flow_type"],
            flow_date=date_from_text(row["flow_date"]),  # type: ignore[arg-type]
            valid_at=date_from_text(row["valid_at"]),  # type: ignore[arg-type]
            amount=decimal_from_text(row["amount"]) or Decimal(0),
            currency=row["currency"],
            asset_id=row["asset_id"],
            account_id=row["account_id"],
            source_type=row["source_type"],
            source_reference=row["source_reference"],
            recorded_at=datetime_from_text(row["recorded_at"]),
            notes=row["notes"],
        )
