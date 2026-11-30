# -*- coding: utf-8 -*-
"""仓储层公共件 / Shared plumbing for repositories.

这一层只做**翻译**：领域对象 ↔ 数据库行。

翻译规则
--------
* 金额 → **十进制字符串（TEXT）**。``Decimal("1E+3")`` 会写成 ``"1E+3"`` 吗？
  不会 —— 一律用 ``format(d, "f")`` 写成定点形式（``"1000"``），
  否则读回来还得再解析一次科学计数法。
* 日期 → ``YYYY-MM-DD``；时间 → ISO 8601。
* 布尔 → 0/1。
* 列表（``evidence_refs``、``unvalued_assets``）→ JSON 字符串。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Sequence

__all__ = [
    "BaseRepository",
    "decimal_to_text",
    "decimal_from_text",
    "date_to_text",
    "date_from_text",
    "datetime_to_text",
    "datetime_from_text",
    "bool_to_int",
    "json_to_text",
    "json_from_text",
    "utc_now",
]


def utc_now() -> datetime:
    """当前 UTC 时间（带时区）。"""
    return datetime.now(timezone.utc)


def decimal_to_text(value: Optional[Decimal]) -> Optional[str]:
    """Decimal → 定点十进制字符串。"""
    if value is None:
        return None
    return format(Decimal(str(value)), "f")


def decimal_from_text(text: Optional[str]) -> Optional[Decimal]:
    """十进制字符串 → Decimal。"""
    if text is None or text == "":
        return None
    return Decimal(text)


def date_to_text(value: Optional[date]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()


def date_from_text(text: Optional[str]) -> Optional[date]:
    if not text:
        return None
    return date.fromisoformat(text)


def datetime_to_text(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()


def datetime_from_text(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    return datetime.fromisoformat(text)


def bool_to_int(value: Optional[bool]) -> Optional[int]:
    if value is None:
        return None
    return 1 if value else 0


def json_to_text(value: Any) -> Optional[str]:
    """任意 JSON 可序列化对象 → 文本（UTF-8，不转义中文）。"""
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def json_from_text(text: Optional[str], default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


class BaseRepository:
    """仓储基类：只提供最基础的读写，不含业务判断。"""

    #: 表名（子类覆盖）。
    table = ""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # -- 低层 ----------------------------------------------------------
    def _execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, tuple(params))

    def _query_one(self, sql: str, params: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
        cur = self.conn.execute(sql, tuple(params))
        return cur.fetchone()

    def _query_all(self, sql: str, params: Sequence[Any] = ()) -> List[sqlite3.Row]:
        cur = self.conn.execute(sql, tuple(params))
        return cur.fetchall()

    def _count(self, sql: str, params: Sequence[Any] = ()) -> int:
        row = self._query_one(sql, params)
        return int(row[0]) if row else 0

    # -- upsert -------------------------------------------------------
    def _upsert(self, table: str, values: Dict[str, Any], key: str = "id") -> None:
        """按 ``key`` 冲突则更新。

        用 SQLite 的 ``ON CONFLICT ... DO UPDATE`` —— 幂等 upsert，
        不会因为重复调用而报"唯一约束冲突"。
        """
        cols = list(values.keys())
        placeholders = ", ".join("?" for _ in cols)
        updates = ", ".join("%s = excluded.%s" % (c, c) for c in cols if c != key)
        sql = "INSERT INTO %s (%s) VALUES (%s)" % (table, ", ".join(cols), placeholders)
        if updates:
            sql += " ON CONFLICT(%s) DO UPDATE SET %s" % (key, updates)
        self.conn.execute(sql, tuple(values[c] for c in cols))

    def _upsert_conflict(
        self, table: str, values: Dict[str, Any], conflict_cols: Sequence[str]
    ) -> None:
        """按**复合唯一键**冲突则更新。

        行情与汇率的唯一键是复合的（``instrument_id + source_id + quote_date +
        price_type``），不能用单列 upsert。
        """
        cols = list(values.keys())
        placeholders = ", ".join("?" for _ in cols)
        updates = ", ".join("%s = excluded.%s" % (c, c) for c in cols if c not in conflict_cols)
        sql = "INSERT INTO %s (%s) VALUES (%s)" % (table, ", ".join(cols), placeholders)
        if updates:
            sql += " ON CONFLICT(%s) DO UPDATE SET %s" % (
                ", ".join(conflict_cols),
                updates,
            )
        self.conn.execute(sql, tuple(values[c] for c in cols))

    def _insert(self, table: str, values: Dict[str, Any]) -> None:
        cols = list(values.keys())
        placeholders = ", ".join("?" for _ in cols)
        sql = "INSERT INTO %s (%s) VALUES (%s)" % (table, ", ".join(cols), placeholders)
        self.conn.execute(sql, tuple(values[c] for c in cols))

    def _row_to_dict(self, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        if row is None:
            return None
        return {k: row[k] for k in row.keys()}

    def _rows_to_dicts(self, rows: Iterable[sqlite3.Row]) -> List[Dict[str, Any]]:
        return [{k: r[k] for k in r.keys()} for r in rows]
