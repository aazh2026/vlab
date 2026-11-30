# -*- coding: utf-8 -*-
"""SQLite 持久化 / SQLite persistence.

对外只暴露三样东西：

* :func:`connect` —— 连接工厂（**每次连接都开外键**）。
* :class:`Database` —— 连接 + 事务 + 迁移。
* ``repositories`` —— 各实体的仓储。

设计基线见 ``docs/database/SQLITE_SCHEMA.md`` 与
``docs/decisions/ADR-002-sqlite.md``。
"""
from __future__ import annotations

from .connection import DEFAULT_FILENAME, Database, connect
from .migrations import MIGRATIONS, migrate

__all__ = [
    "DEFAULT_FILENAME",
    "Database",
    "connect",
    "MIGRATIONS",
    "migrate",
    "repositories",
]
