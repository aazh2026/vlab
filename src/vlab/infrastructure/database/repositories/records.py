# -*- coding: utf-8 -*-
"""快照、审计、导入批次与设置仓储 / Snapshots, audit, imports and settings.

快照是**计算结果**，不是原始业务数据
------------------------------------
``wealth_snapshots`` 存的是某次计算的结论 + 它用的输入版本
（``data_revision``）+ 计算口径版本（``calculation_version``）。
有了这三样，历史快照才能被重新验证。

审计是**统一入口**
-----------------
导入、手工修改、自动行情更新都写同一种 ``audit_events`` 行，
这样从任一结果都能追溯到原始操作。
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from ....domains.wealth.models import UnvaluedItem, WealthSnapshot
from .base import (
    BaseRepository,
    date_from_text,
    date_to_text,
    datetime_from_text,
    datetime_to_text,
    decimal_from_text,
    decimal_to_text,
    json_from_text,
    json_to_text,
    utc_now,
)

__all__ = [
    "WealthSnapshotRepository",
    "AuditEventRepository",
    "ImportBatchRepository",
    "ImportRowRepository",
    "SettingsRepository",
]


def _unvalued_to_json(items: List[UnvaluedItem]) -> str:
    return json_to_text(
        [
            {
                "subject_type": i.subject_type,
                "subject_id": i.subject_id,
                "name": i.name,
                "currency": i.currency,
                "reason": i.reason,
            }
            for i in items
        ]
    )


def _unvalued_from_json(text: Optional[str]) -> List[UnvaluedItem]:
    raw = json_from_text(text, default=[]) or []
    out: List[UnvaluedItem] = []
    for item in raw:
        try:
            out.append(
                UnvaluedItem(
                    subject_type=item["subject_type"],
                    subject_id=item["subject_id"],
                    name=item["name"],
                    currency=item["currency"],
                    reason=item["reason"],
                )
            )
        except (KeyError, TypeError):
            continue
    return out


class WealthSnapshotRepository(BaseRepository):
    table = "wealth_snapshots"

    def save(self, snapshot: WealthSnapshot) -> None:
        values = {
            "id": snapshot.id,
            "household_id": snapshot.household_id,
            "as_of_date": date_to_text(snapshot.as_of_date),
            "base_currency": snapshot.base_currency,
            "total_assets": decimal_to_text(snapshot.total_assets),
            "total_liabilities": decimal_to_text(snapshot.total_liabilities),
            "net_worth": decimal_to_text(snapshot.net_worth),
            "unvalued_assets": _unvalued_to_json(snapshot.unvalued),
            "data_revision": snapshot.data_revision,
            "calculation_version": snapshot.calculation_version,
            "calculated_at": datetime_to_text(snapshot.calculated_at or utc_now()),
        }
        # 同一 (household, 日期, 输入版本) 只留一行：复用已有行的 id，
        # 免得撞上主键冲突。
        existing = self._query_one(
            "SELECT id FROM wealth_snapshots"
            " WHERE household_id = ? AND as_of_date = ? AND data_revision = ?",
            (snapshot.household_id, date_to_text(snapshot.as_of_date), snapshot.data_revision),
        )
        if existing is not None:
            values["id"] = existing["id"]
        self._upsert("wealth_snapshots", values, key="id")

    def get(self, snapshot_id: str) -> Optional[WealthSnapshot]:
        row = self._query_one("SELECT * FROM wealth_snapshots WHERE id = ?", (snapshot_id,))
        return self._from_row(row) if row else None

    def list_by_household(self, household_id: str) -> List[WealthSnapshot]:
        rows = self._query_all(
            "SELECT * FROM wealth_snapshots WHERE household_id = ?"
            " ORDER BY as_of_date, data_revision",
            (household_id,),
        )
        return [self._from_row(r) for r in rows]

    def latest(self, household_id: str) -> Optional[WealthSnapshot]:
        row = self._query_one(
            "SELECT * FROM wealth_snapshots WHERE household_id = ?"
            " ORDER BY as_of_date DESC, calculated_at DESC LIMIT 1",
            (household_id,),
        )
        return self._from_row(row) if row else None

    @staticmethod
    def _from_row(row: sqlite3.Row) -> WealthSnapshot:
        return WealthSnapshot(
            id=row["id"],
            household_id=row["household_id"],
            as_of_date=date_from_text(row["as_of_date"]),  # type: ignore[arg-type]
            base_currency=row["base_currency"],
            total_assets=decimal_from_text(row["total_assets"]) or Decimal(0),
            total_liabilities=decimal_from_text(row["total_liabilities"]) or Decimal(0),
            net_worth=decimal_from_text(row["net_worth"]) or Decimal(0),
            data_revision=row["data_revision"],
            calculation_version=row["calculation_version"],
            calculated_at=datetime_from_text(row["calculated_at"]),
            unvalued=_unvalued_from_json(row["unvalued_assets"]),
        )


class AuditEventRepository(BaseRepository):
    table = "audit_events"

    def record(
        self,
        event_id: str,
        entity_type: str,
        entity_id: str,
        action: str,
        before: Optional[Dict[str, Any]] = None,
        after: Optional[Dict[str, Any]] = None,
        reason: Optional[str] = None,
        occurred_at: Optional[datetime] = None,
    ) -> None:
        self._insert(
            "audit_events",
            {
                "id": event_id,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "action": action,
                "before_data": json_to_text(before),
                "after_data": json_to_text(after),
                "occurred_at": datetime_to_text(occurred_at or utc_now()),
                "reason": reason,
            },
        )

    def list_for_entity(self, entity_type: str, entity_id: str) -> List[Dict[str, Any]]:
        rows = self._query_all(
            "SELECT * FROM audit_events WHERE entity_type = ? AND entity_id = ?"
            " ORDER BY occurred_at, id",
            (entity_type, entity_id),
        )
        return [self._row_to_dict(r) for r in rows]  # type: ignore[misc]

    def count(self) -> int:
        return self._count("SELECT COUNT(*) FROM audit_events")


class ImportBatchRepository(BaseRepository):
    table = "import_batches"

    def save(
        self,
        batch_id: str,
        file_name: str,
        import_type: str,
        status: str = "staged",
        total_rows: int = 0,
        success_rows: int = 0,
        error_rows: int = 0,
        skipped_rows: int = 0,
        created_at: Optional[datetime] = None,
        committed_at: Optional[datetime] = None,
    ) -> None:
        self._upsert(
            "import_batches",
            {
                "id": batch_id,
                "file_name": file_name,
                "import_type": import_type,
                "status": status,
                "total_rows": total_rows,
                "success_rows": success_rows,
                "error_rows": error_rows,
                "skipped_rows": skipped_rows,
                "created_at": datetime_to_text(created_at or utc_now()),
                "committed_at": datetime_to_text(committed_at),
            },
        )

    def get(self, batch_id: str) -> Optional[Dict[str, Any]]:
        row = self._query_one("SELECT * FROM import_batches WHERE id = ?", (batch_id,))
        return self._row_to_dict(row)

    def list_all(self) -> List[Dict[str, Any]]:
        rows = self._query_all("SELECT * FROM import_batches ORDER BY created_at DESC")
        return [self._row_to_dict(r) for r in rows]  # type: ignore[misc]

    def mark_committed(self, batch_id: str, committed_at: Optional[datetime] = None) -> None:
        self._execute(
            "UPDATE import_batches SET status = 'committed', committed_at = ? WHERE id = ?",
            (datetime_to_text(committed_at or utc_now()), batch_id),
        )


class ImportRowRepository(BaseRepository):
    table = "import_rows"

    def save(
        self,
        row_id: str,
        batch_id: str,
        row_number: int,
        raw_data: str,
        status: str = "pending",
        normalized_data: Optional[str] = None,
        error_message: Optional[str] = None,
        created_at: Optional[datetime] = None,
    ) -> None:
        self._upsert_conflict(
            "import_rows",
            {
                "id": row_id,
                "batch_id": batch_id,
                "row_number": row_number,
                "raw_data": raw_data,
                "normalized_data": normalized_data,
                "status": status,
                "error_message": error_message,
                "created_at": datetime_to_text(created_at or utc_now()),
            },
            ("batch_id", "row_number"),
        )

    def list_for_batch(self, batch_id: str) -> List[Dict[str, Any]]:
        rows = self._query_all(
            "SELECT * FROM import_rows WHERE batch_id = ? ORDER BY row_number",
            (batch_id,),
        )
        return [self._row_to_dict(r) for r in rows]  # type: ignore[misc]

    def count_by_status(self, batch_id: str) -> Dict[str, int]:
        rows = self._query_all(
            "SELECT status, COUNT(*) AS n FROM import_rows WHERE batch_id = ?"
            " GROUP BY status",
            (batch_id,),
        )
        return {r["status"]: int(r["n"]) for r in rows}


class SettingsRepository(BaseRepository):
    table = "app_settings"

    def set(self, key: str, value: str) -> None:
        self._upsert(
            "app_settings",
            {"key": key, "value": value, "updated_at": datetime_to_text(utc_now())},
            key="key",
        )

    def get(self, key: str) -> Optional[str]:
        row = self._query_one("SELECT value FROM app_settings WHERE key = ?", (key,))
        return row["value"] if row else None

    def all_settings(self) -> Dict[str, str]:
        rows = self._query_all("SELECT key, value FROM app_settings ORDER BY key")
        return {r["key"]: r["value"] for r in rows}
