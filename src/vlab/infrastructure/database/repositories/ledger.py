# -*- coding: utf-8 -*-
"""账本主表仓储 / Ledger repositories.

覆盖：households、accounts、asset_categories、instruments、assets、
holdings、liabilities、liability_snapshots。

两条纪律在这里也要成立
----------------------
* **归档不删除历史**：``accounts`` / ``assets`` 的 ``status`` 变化即可，
  仓储层**不提供**物理删除方法。
* **持仓是投影**：``HoldingRepository.replace_for_household`` 用流水重算的结果
  整体替换投影，并保持与 ``transactions`` 的对账入口
  （见 ``vlab.domains.wealth.rules.detect_reconciliation_gaps``）。
"""
from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from typing import List, Optional, Sequence

from ....domains.accounts.models import Account
from ....domains.assets.models import Asset, AssetCategory, FinancialInstrument
from ....domains.holdings.models import Holding
from ....domains.liabilities.models import Liability, LiabilitySnapshot
from ....domains.wealth.models import Household
from .base import (
    BaseRepository,
    bool_to_int,
    date_from_text,
    date_to_text,
    decimal_from_text,
    decimal_to_text,
    datetime_from_text,
    datetime_to_text,
    utc_now,
)

__all__ = [
    "HouseholdRepository",
    "AccountRepository",
    "CategoryRepository",
    "InstrumentRepository",
    "AssetRepository",
    "HoldingRepository",
    "LiabilityRepository",
    "LiabilitySnapshotRepository",
]


class HouseholdRepository(BaseRepository):
    table = "households"

    def save(self, household: Household) -> None:
        now = utc_now()
        self._upsert(
            "households",
            {
                "id": household.id,
                "name": household.name,
                "base_currency": household.base_currency,
                "timezone": household.timezone,
                "valuation_date": date_to_text(household.valuation_date),
                "created_at": datetime_to_text(household.created_at or now),
                "updated_at": datetime_to_text(household.updated_at or now),
            },
        )

    def get(self, household_id: str) -> Optional[Household]:
        row = self._query_one("SELECT * FROM households WHERE id = ?", (household_id,))
        if row is None:
            return None
        return Household(
            id=row["id"],
            name=row["name"],
            base_currency=row["base_currency"],
            timezone=row["timezone"],
            valuation_date=date_from_text(row["valuation_date"]),
            created_at=datetime_from_text(row["created_at"]),
            updated_at=datetime_from_text(row["updated_at"]),
        )

    def list_all(self) -> List[Household]:
        rows = self._query_all("SELECT * FROM households ORDER BY id")
        return [self.get(r["id"]) for r in rows]  # type: ignore[misc]

    def set_base_currency(self, household_id: str, currency: str) -> None:
        """改本位币。**不动任何原始金额** —— 历史视图用新本位币重算。"""
        self._execute(
            "UPDATE households SET base_currency = ?, updated_at = ? WHERE id = ?",
            (currency.upper(), datetime_to_text(utc_now()), household_id),
        )


class AccountRepository(BaseRepository):
    table = "accounts"

    def save(self, account: Account) -> None:
        now = utc_now()
        self._upsert(
            "accounts",
            {
                "id": account.id,
                "household_id": account.household_id,
                "name": account.name,
                "account_type": account.account_type,
                "institution": account.institution,
                "currency": account.currency,
                "status": account.status,
                "created_at": datetime_to_text(account.created_at or now),
                "updated_at": datetime_to_text(account.updated_at or now),
            },
        )

    def get(self, account_id: str) -> Optional[Account]:
        row = self._query_one("SELECT * FROM accounts WHERE id = ?", (account_id,))
        if row is None:
            return None
        return Account(
            id=row["id"],
            household_id=row["household_id"],
            name=row["name"],
            account_type=row["account_type"],
            currency=row["currency"],
            institution=row["institution"],
            status=row["status"],
            created_at=datetime_from_text(row["created_at"]),
            updated_at=datetime_from_text(row["updated_at"]),
        )

    def list_by_household(self, household_id: str) -> List[Account]:
        rows = self._query_all(
            "SELECT id FROM accounts WHERE household_id = ? ORDER BY id", (household_id,)
        )
        return [self.get(r["id"]) for r in rows]  # type: ignore[misc]

    def archive(self, account_id: str) -> None:
        """归档（保留历史交易与历史估值）。"""
        self._execute(
            "UPDATE accounts SET status = 'ARCHIVED', updated_at = ? WHERE id = ?",
            (datetime_to_text(utc_now()), account_id),
        )


class CategoryRepository(BaseRepository):
    table = "asset_categories"

    def save(self, category: AssetCategory) -> None:
        self._upsert(
            "asset_categories",
            {
                "id": category.id,
                "parent_id": category.parent_id,
                "code": category.code,
                "name": category.name,
                "asset_class": category.asset_class,
                "is_active": bool_to_int(category.is_active),
            },
        )

    def get(self, category_id: str) -> Optional[AssetCategory]:
        row = self._query_one(
            "SELECT * FROM asset_categories WHERE id = ?", (category_id,)
        )
        if row is None:
            return None
        return AssetCategory(
            id=row["id"],
            code=row["code"],
            name=row["name"],
            asset_class=row["asset_class"],
            parent_id=row["parent_id"],
            is_active=bool(row["is_active"]),
        )

    def get_by_code(self, code: str) -> Optional[AssetCategory]:
        row = self._query_one("SELECT id FROM asset_categories WHERE code = ?", (code,))
        return self.get(row["id"]) if row else None

    def list_all(self) -> List[AssetCategory]:
        rows = self._query_all("SELECT id FROM asset_categories ORDER BY code")
        return [self.get(r["id"]) for r in rows]  # type: ignore[misc]


class InstrumentRepository(BaseRepository):
    table = "instruments"

    def save(self, instrument: FinancialInstrument) -> None:
        self._upsert(
            "instruments",
            {
                "id": instrument.id,
                "symbol": instrument.symbol,
                "market": instrument.market,
                "currency": instrument.currency,
                "quote_source": instrument.quote_source,
            },
        )

    def get(self, instrument_id: str) -> Optional[FinancialInstrument]:
        row = self._query_one("SELECT * FROM instruments WHERE id = ?", (instrument_id,))
        if row is None:
            return None
        return FinancialInstrument(
            id=row["id"],
            symbol=row["symbol"],
            market=row["market"],
            currency=row["currency"],
            quote_source=row["quote_source"],
        )

    def get_by_symbol(self, market: str, symbol: str) -> Optional[FinancialInstrument]:
        row = self._query_one(
            "SELECT id FROM instruments WHERE market = ? AND symbol = ?", (market, symbol)
        )
        return self.get(row["id"]) if row else None


class AssetRepository(BaseRepository):
    table = "assets"

    def save(self, asset: Asset) -> None:
        now = utc_now()
        self._upsert(
            "assets",
            {
                "id": asset.id,
                "household_id": asset.household_id,
                "account_id": asset.account_id,
                "category_id": asset.category_id,
                "instrument_id": asset.instrument_id,
                "name": asset.name,
                "asset_type": asset.asset_type,
                "subtype": asset.subtype,
                "currency": asset.currency,
                "acquisition_date": date_to_text(asset.acquisition_date),
                "valuation_method": asset.valuation_method,
                "market_symbol": asset.market_symbol,
                "ownership_ratio": decimal_to_text(asset.ownership_ratio),
                "status": asset.status,
                "description": asset.description,
                "created_at": datetime_to_text(asset.created_at or now),
                "updated_at": datetime_to_text(asset.updated_at or now),
            },
        )

    def get(self, asset_id: str) -> Optional[Asset]:
        row = self._query_one("SELECT * FROM assets WHERE id = ?", (asset_id,))
        if row is None:
            return None
        return Asset(
            id=row["id"],
            household_id=row["household_id"],
            name=row["name"],
            asset_type=row["asset_type"],
            currency=row["currency"],
            category_id=row["category_id"],
            account_id=row["account_id"],
            instrument_id=row["instrument_id"],
            subtype=row["subtype"],
            acquisition_date=date_from_text(row["acquisition_date"]),
            valuation_method=row["valuation_method"],
            market_symbol=row["market_symbol"],
            ownership_ratio=decimal_from_text(row["ownership_ratio"]) or Decimal(1),
            status=row["status"],
            description=row["description"],
            created_at=datetime_from_text(row["created_at"]),
            updated_at=datetime_from_text(row["updated_at"]),
        )

    def list_by_household(self, household_id: str) -> List[Asset]:
        rows = self._query_all(
            "SELECT id FROM assets WHERE household_id = ? ORDER BY id", (household_id,)
        )
        return [self.get(r["id"]) for r in rows]  # type: ignore[misc]

    def archive(self, asset_id: str) -> None:
        self._execute(
            "UPDATE assets SET status = 'ARCHIVED', updated_at = ? WHERE id = ?",
            (datetime_to_text(utc_now()), asset_id),
        )


class HoldingRepository(BaseRepository):
    table = "holdings"

    def save(self, holding: Holding) -> None:
        self._upsert(
            "holdings",
            {
                "id": holding.id,
                "household_id": holding.household_id,
                "asset_id": holding.asset_id,
                "account_id": holding.account_id,
                "quantity": decimal_to_text(holding.quantity),
                "average_cost": decimal_to_text(holding.average_cost),
                "currency": holding.currency,
                "as_of_date": date_to_text(holding.as_of_date) or "0001-01-01",
                "updated_at": datetime_to_text(utc_now()),
            },
            key="id",
        )

    def get(self, asset_id: str, account_id: str) -> Optional[Holding]:
        row = self._query_one(
            "SELECT * FROM holdings WHERE asset_id = ? AND account_id = ?",
            (asset_id, account_id),
        )
        if row is None:
            return None
        return Holding(
            id=row["id"],
            household_id=row["household_id"],
            asset_id=row["asset_id"],
            account_id=row["account_id"],
            quantity=decimal_from_text(row["quantity"]) or Decimal(0),
            currency=row["currency"],
            average_cost=decimal_from_text(row["average_cost"]),
            as_of_date=date_from_text(row["as_of_date"]),
        )

    def list_by_household(self, household_id: str) -> List[Holding]:
        rows = self._query_all(
            "SELECT asset_id, account_id FROM holdings"
            " WHERE household_id = ? ORDER BY asset_id, account_id",
            (household_id,),
        )
        return [self.get(r["asset_id"], r["account_id"]) for r in rows]  # type: ignore[misc]

    def replace_for_household(
        self, household_id: str, holdings: Sequence[Holding]
    ) -> None:
        """用重算结果整体替换某个 household 的持仓投影。

        投影是**派生数据**，所以可以整体替换；事实（交易流水）不动。
        """
        self._execute("DELETE FROM holdings WHERE household_id = ?", (household_id,))
        for h in holdings:
            self.save(h)


class LiabilityRepository(BaseRepository):
    table = "liabilities"

    def save(self, liability: Liability) -> None:
        now = utc_now()
        self._upsert(
            "liabilities",
            {
                "id": liability.id,
                "household_id": liability.household_id,
                "account_id": liability.account_id,
                "name": liability.name,
                "liability_type": liability.liability_type,
                "currency": liability.currency,
                "original_principal": decimal_to_text(liability.original_principal),
                "outstanding_principal": decimal_to_text(liability.outstanding_principal),
                "ownership_ratio": decimal_to_text(liability.ownership_ratio),
                "interest_rate": decimal_to_text(liability.interest_rate),
                "repayment_method": liability.repayment_method,
                "start_date": date_to_text(liability.start_date),
                "maturity_date": date_to_text(liability.maturity_date),
                "status": liability.status,
                "created_at": datetime_to_text(liability.created_at or now),
                "updated_at": datetime_to_text(liability.updated_at or now),
            },
        )

    def get(self, liability_id: str) -> Optional[Liability]:
        row = self._query_one("SELECT * FROM liabilities WHERE id = ?", (liability_id,))
        if row is None:
            return None
        return Liability(
            id=row["id"],
            household_id=row["household_id"],
            name=row["name"],
            liability_type=row["liability_type"],
            currency=row["currency"],
            original_principal=decimal_from_text(row["original_principal"]) or Decimal(0),
            outstanding_principal=decimal_from_text(row["outstanding_principal"]) or Decimal(0),
            ownership_ratio=decimal_from_text(row["ownership_ratio"]) or Decimal(1),
            interest_rate=decimal_from_text(row["interest_rate"]),
            repayment_method=row["repayment_method"],
            account_id=row["account_id"],
            start_date=date_from_text(row["start_date"]),
            maturity_date=date_from_text(row["maturity_date"]),
            status=row["status"],
            created_at=datetime_from_text(row["created_at"]),
            updated_at=datetime_from_text(row["updated_at"]),
        )

    def list_by_household(self, household_id: str) -> List[Liability]:
        rows = self._query_all(
            "SELECT id FROM liabilities WHERE household_id = ? ORDER BY id", (household_id,)
        )
        return [self.get(r["id"]) for r in rows]  # type: ignore[misc]


class LiabilitySnapshotRepository(BaseRepository):
    table = "liability_snapshots"

    def save(self, snapshot: LiabilitySnapshot) -> None:
        self._upsert(
            "liability_snapshots",
            {
                "id": snapshot.id,
                "liability_id": snapshot.liability_id,
                "as_of_date": date_to_text(snapshot.as_of_date),
                "outstanding_principal": decimal_to_text(snapshot.outstanding_principal),
                "currency": snapshot.currency,
                "source": snapshot.source,
                "recorded_at": datetime_to_text(snapshot.recorded_at or utc_now()),
            },
        )

    def list_for_liability(self, liability_id: str) -> List[LiabilitySnapshot]:
        rows = self._query_all(
            "SELECT * FROM liability_snapshots WHERE liability_id = ?"
            " ORDER BY as_of_date, recorded_at",
            (liability_id,),
        )
        return [
            LiabilitySnapshot(
                id=r["id"],
                liability_id=r["liability_id"],
                as_of_date=date_from_text(r["as_of_date"]),  # type: ignore[arg-type]
                outstanding_principal=decimal_from_text(r["outstanding_principal"])
                or Decimal(0),
                currency=r["currency"],
                source=r["source"],
                recorded_at=datetime_from_text(r["recorded_at"]),
            )
            for r in rows
        ]

    def latest(self, liability_id: str, as_of: Optional[date] = None) -> Optional[LiabilitySnapshot]:
        """某个时点（默认最新）的负债余额。

        ``source`` 区分 scheduled / actual / manual —— 调用方要自己决定用哪种。
        """
        if as_of is None:
            rows = self._query_all(
                "SELECT * FROM liability_snapshots WHERE liability_id = ?"
                " ORDER BY as_of_date DESC, recorded_at DESC LIMIT 1",
                (liability_id,),
            )
        else:
            rows = self._query_all(
                "SELECT * FROM liability_snapshots WHERE liability_id = ? AND as_of_date <= ?"
                " ORDER BY as_of_date DESC, recorded_at DESC LIMIT 1",
                (liability_id, date_to_text(as_of)),
            )
        if not rows:
            return None
        r = rows[0]
        return LiabilitySnapshot(
            id=r["id"],
            liability_id=r["liability_id"],
            as_of_date=date_from_text(r["as_of_date"]),  # type: ignore[arg-type]
            outstanding_principal=decimal_from_text(r["outstanding_principal"]) or Decimal(0),
            currency=r["currency"],
            source=r["source"],
            recorded_at=datetime_from_text(r["recorded_at"]),
        )
