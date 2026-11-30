# -*- coding: utf-8 -*-
"""行情、汇率与估值仓储 / Market data, FX and valuation repositories.

两条纪律
--------
* **行情带来源。** 每条 ``market_quotes`` 都有 ``source_id`` 与 ``provenance``
  （``actual`` / ``proxy`` / ``synthetic`` / ``user_entered`` / ``imported``）——
  进入财富账本**不会**让代理数据自动变成真实行情。
* **取不到就是取不到。** 汇率缺失时 :meth:`FxRateRepository.latest` 返回
  ``None``，**不返回 0 也不返回 1** —— 调用方必须把它记成"未完成估值"。
"""
from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from typing import List, Optional

from ....domains.valuation.models import (
    DataSource,
    MarketQuote,
    Valuation,
)
from .base import (
    BaseRepository,
    bool_to_int,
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
    "DataSourceRepository",
    "MarketQuoteRepository",
    "FxRateRepository",
    "ValuationRepository",
]


class DataSourceRepository(BaseRepository):
    table = "data_sources"

    def save(self, source: DataSource) -> None:
        self._upsert(
            "data_sources",
            {
                "id": source.id,
                "name": source.name,
                "provider_type": source.provider_type,
                "description": source.description,
                "is_enabled": bool_to_int(source.is_enabled),
                "created_at": datetime_to_text(utc_now()),
            },
        )

    def get(self, source_id: str) -> Optional[DataSource]:
        row = self._query_one("SELECT * FROM data_sources WHERE id = ?", (source_id,))
        if row is None:
            return None
        return DataSource(
            id=row["id"],
            name=row["name"],
            provider_type=row["provider_type"],
            description=row["description"],
            is_enabled=bool(row["is_enabled"]),
        )

    def list_all(self) -> List[DataSource]:
        rows = self._query_all("SELECT id FROM data_sources ORDER BY id")
        return [self.get(r["id"]) for r in rows]  # type: ignore[misc]

    def set_enabled(self, source_id: str, enabled: bool) -> None:
        self._execute(
            "UPDATE data_sources SET is_enabled = ? WHERE id = ?",
            (bool_to_int(enabled), source_id),
        )


class MarketQuoteRepository(BaseRepository):
    table = "market_quotes"

    #: 复合唯一键（与 schema 一致）。
    CONFLICT_COLS = ("instrument_id", "source_id", "quote_date", "price_type")

    def save(self, quote: MarketQuote) -> None:
        self._upsert_conflict(
            "market_quotes",
            {
                "id": quote.id,
                "instrument_id": quote.instrument_id,
                "source_id": quote.source_id,
                "quote_date": date_to_text(quote.quote_date),
                "price": decimal_to_text(quote.price),
                "currency": quote.currency,
                "price_type": quote.price_type,
                "quality_status": quote.quality_status,
                "provenance": quote.provenance,
                "retrieved_at": datetime_to_text(quote.retrieved_at or utc_now()),
            },
            self.CONFLICT_COLS,
        )

    def get(self, quote_id: str) -> Optional[MarketQuote]:
        row = self._query_one("SELECT * FROM market_quotes WHERE id = ?", (quote_id,))
        return self._from_row(row) if row else None

    def delete_for(self, instrument_id: str, source_id: str, price_type: str) -> int:
        """删掉某个标的在某个来源下、某种价格类型的全部报价，返回删掉的条数。

        **这张表是投影，不是账本。**
        账本（交易、持仓、负债）只追加不改写 —— 错了用冲正、用归档。
        行情不一样：它是"缓存 + 引擎加工"算出来的**派生数据**，随时能重算；
        重算之后留着一代旧行，只会让"库里"和"报告里"对不上：
        有人查库拿到一个报告里已经没有的价格，却没人告诉他它过期了。
        所以刷新行情是**整段替换** —— 一次落地之后，库里就是这一次的行情。

        要留历史快照，另建快照表 —— 别拿这张表当历史。
        """
        cur = self._execute(
            "DELETE FROM market_quotes "
            "WHERE instrument_id = ? AND source_id = ? AND price_type = ?",
            (instrument_id, source_id, price_type),
        )
        return cur.rowcount or 0

    def list_for_instrument(
        self,
        instrument_id: str,
        start: Optional[date] = None,
        end: Optional[date] = None,
    ) -> List[MarketQuote]:
        sql = "SELECT * FROM market_quotes WHERE instrument_id = ?"
        params: List[object] = [instrument_id]
        if start is not None:
            sql += " AND quote_date >= ?"
            params.append(date_to_text(start))
        if end is not None:
            sql += " AND quote_date <= ?"
            params.append(date_to_text(end))
        sql += " ORDER BY quote_date, source_id, price_type"
        return [self._from_row(r) for r in self._query_all(sql, params)]

    def latest(
        self,
        instrument_id: str,
        source_id: Optional[str] = None,
        as_of: Optional[date] = None,
    ) -> Optional[MarketQuote]:
        """某个标的在 ``as_of``（默认最新）的报价。

        取不到返回 ``None`` —— 调用方要显示"缺行情"，不能拿 0 当价格。
        """
        sql = "SELECT * FROM market_quotes WHERE instrument_id = ?"
        params: List[object] = [instrument_id]
        if source_id is not None:
            sql += " AND source_id = ?"
            params.append(source_id)
        if as_of is not None:
            sql += " AND quote_date <= ?"
            params.append(date_to_text(as_of))
        sql += " ORDER BY quote_date DESC, retrieved_at DESC LIMIT 1"
        row = self._query_one(sql, params)
        return self._from_row(row) if row else None

    def count(self) -> int:
        return self._count("SELECT COUNT(*) FROM market_quotes")

    @staticmethod
    def _from_row(row: sqlite3.Row) -> MarketQuote:
        return MarketQuote(
            id=row["id"],
            instrument_id=row["instrument_id"],
            source_id=row["source_id"],
            quote_date=date_from_text(row["quote_date"]),  # type: ignore[arg-type]
            price=decimal_from_text(row["price"]) or Decimal(0),
            currency=row["currency"],
            price_type=row["price_type"],
            quality_status=row["quality_status"],
            provenance=row["provenance"],
            retrieved_at=datetime_from_text(row["retrieved_at"]),
        )


class FxRateRepository(BaseRepository):
    table = "fx_rates"

    CONFLICT_COLS = ("base_currency", "quote_currency", "rate_date", "source_id")

    def save(self, rate) -> None:
        """写入一条汇率。

        ``rate`` 是 :class:`vlab.core.currency.FxRate`（base→quote）。
        行 id 由复合唯一键派生 —— 同一对同一天同一来源只有一行。
        """
        self._upsert_conflict(
            "fx_rates",
            {
                "id": self._row_id(rate),
                "base_currency": rate.base_currency,
                "quote_currency": rate.quote_currency,
                "rate_date": date_to_text(rate.rate_date),
                "rate": decimal_to_text(rate.rate),
                "source_id": rate.source_id,
                "quality_status": rate.quality_status,
                "retrieved_at": datetime_to_text(rate.retrieved_at or utc_now()),
            },
            self.CONFLICT_COLS,
        )

    @staticmethod
    def _row_id(rate) -> str:
        return "fx:%s:%s:%s:%s" % (
            rate.base_currency,
            rate.quote_currency,
            date_to_text(rate.rate_date),
            rate.source_id or "na",
        )

    def list_between(
        self,
        base_currency: str,
        quote_currency: str,
        start: date,
        end: date,
    ) -> List:
        rows = self._query_all(
            "SELECT * FROM fx_rates WHERE base_currency = ? AND quote_currency = ?"
            " AND rate_date >= ? AND rate_date <= ? ORDER BY rate_date",
            (
                base_currency.upper(),
                quote_currency.upper(),
                date_to_text(start),
                date_to_text(end),
            ),
        )
        return [self._from_row(r) for r in rows]

    def latest(
        self,
        base_currency: str,
        quote_currency: str,
        as_of: Optional[date] = None,
        source_id: Optional[str] = None,
    ):
        """取汇率。**取不到返回 ``None``**（不是 0，也不是 1）。"""
        sql = (
            "SELECT * FROM fx_rates WHERE base_currency = ? AND quote_currency = ?"
        )
        params: List[object] = [base_currency.upper(), quote_currency.upper()]
        if source_id is not None:
            sql += " AND source_id = ?"
            params.append(source_id)
        if as_of is not None:
            sql += " AND rate_date <= ?"
            params.append(date_to_text(as_of))
        sql += " ORDER BY rate_date DESC, retrieved_at DESC LIMIT 1"
        row = self._query_one(sql, params)
        return self._from_row(row) if row else None

    def count(self) -> int:
        return self._count("SELECT COUNT(*) FROM fx_rates")

    @staticmethod
    def _from_row(row: sqlite3.Row):
        from ....core.currency import FxRate

        return FxRate(
            base_currency=row["base_currency"],
            quote_currency=row["quote_currency"],
            rate_date=date_from_text(row["rate_date"]),  # type: ignore[arg-type]
            rate=decimal_from_text(row["rate"]) or Decimal(0),
            source_id=row["source_id"],
            quality_status=row["quality_status"],
            retrieved_at=datetime_from_text(row["retrieved_at"]),
        )


class ValuationRepository(BaseRepository):
    table = "valuations"

    def save(self, valuation: Valuation) -> None:
        self._upsert(
            "valuations",
            {
                "id": valuation.id,
                "asset_id": valuation.asset_id,
                "valuation_date": date_to_text(valuation.valuation_date),
                "amount": decimal_to_text(valuation.amount),
                "currency": valuation.currency,
                "method": valuation.method,
                "source_id": valuation.source_id,
                "quality_status": valuation.quality_status,
                "confidence": decimal_to_text(valuation.confidence),
                "fx_rate": decimal_to_text(valuation.fx_rate),
                "fx_rate_date": date_to_text(valuation.fx_rate_date),
                "fx_source_id": valuation.fx_source_id,
                "evidence_refs": json_to_text(valuation.evidence_refs),
                "recorded_at": datetime_to_text(valuation.recorded_at or utc_now()),
                "notes": valuation.notes,
            },
        )

    def get(self, valuation_id: str) -> Optional[Valuation]:
        row = self._query_one("SELECT * FROM valuations WHERE id = ?", (valuation_id,))
        return self._from_row(row) if row else None

    def list_for_asset(
        self, asset_id: str, as_of: Optional[date] = None
    ) -> List[Valuation]:
        """某个资产的估值候选。

        ``as_of`` 给出时**只取该日期及之前**的估值 —— 历史视图绝不能用未来
        的估值回填。
        """
        sql = "SELECT * FROM valuations WHERE asset_id = ?"
        params: List[object] = [asset_id]
        if as_of is not None:
            sql += " AND valuation_date <= ?"
            params.append(date_to_text(as_of))
        sql += " ORDER BY valuation_date, recorded_at"
        return [self._from_row(r) for r in self._query_all(sql, params)]

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Valuation:
        return Valuation(
            id=row["id"],
            asset_id=row["asset_id"],
            valuation_date=date_from_text(row["valuation_date"]),  # type: ignore[arg-type]
            amount=decimal_from_text(row["amount"]) or Decimal(0),
            currency=row["currency"],
            method=row["method"],
            source_id=row["source_id"],
            quality_status=row["quality_status"],
            confidence=decimal_from_text(row["confidence"]),
            fx_rate=decimal_from_text(row["fx_rate"]),
            fx_rate_date=date_from_text(row["fx_rate_date"]),
            fx_source_id=row["fx_source_id"],
            evidence_refs=json_from_text(row["evidence_refs"], default=None),
            recorded_at=datetime_from_text(row["recorded_at"]),
            notes=row["notes"],
        )
