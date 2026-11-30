# -*- coding: utf-8 -*-
"""连接工厂与事务边界 / Connection factory and transactions.

三条纪律
--------
1. **每次连接都开外键。** ``PRAGMA foreign_keys = ON`` 写在连接工厂里，
   不能只在初始化脚本里开一次 —— 否则别处新开的连接会静默失去外键保护，
   "资产必须属于同一个 household"这种约束就形同虚设。
2. **手动控制事务。** ``isolation_level=None`` → 显式 ``BEGIN`` / ``COMMIT`` /
   ``ROLLBACK``；事务边界由 Application Service 决定，仓储层不偷偷提交
   （见 ``docs/architecture/MODULE_BOUNDARIES.md`` 的事务边界表）。
3. **这里不碰业务语义。** 金额怎么存、哪张表能删，都不是这一层的决定。
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator, List, Optional

__all__ = ["DEFAULT_FILENAME", "connect", "Database"]

#: 默认数据库文件名（单文件本地库，见 ADR-002）。
DEFAULT_FILENAME = "vlab.db"


def connect(path: str) -> sqlite3.Connection:
    """打开一个连接，并把它配置成项目约定的样子。

    >>> conn = connect(":memory:")
    >>> conn.execute("PRAGMA foreign_keys").fetchone()[0]
    1
    """
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


class Database:
    """一个数据库句柄：连接、事务、迁移。

    用法::

        with Database("vlab.db") as db:
            db.migrate()
            with db.transaction() as conn:
                ...
    """

    def __init__(self, path: str = DEFAULT_FILENAME):
        self.path = path
        self._conn: Optional[sqlite3.Connection] = None
        self._savepoint_seq = 0

    # -- 连接 ----------------------------------------------------------
    @property
    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = connect(self.path)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- 事务 ----------------------------------------------------------
    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """显式事务。嵌套时退化成 SAVEPOINT（最外层才提交）。

        异常时回滚并**原样抛出** —— 不吞异常，不"记一条日志然后继续"。
        """
        conn = self.connection
        if conn.in_transaction:
            self._savepoint_seq += 1
            name = "vlab_sp_%d" % self._savepoint_seq
            conn.execute("SAVEPOINT %s" % name)
            try:
                yield conn
            except Exception:
                conn.execute("ROLLBACK TO %s" % name)
                conn.execute("RELEASE %s" % name)
                raise
            else:
                conn.execute("RELEASE %s" % name)
        else:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except Exception:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")

    # -- 迁移 ----------------------------------------------------------
    def migrate(self) -> List[str]:
        """应用尚未应用的迁移，返回本次应用的迁移名。"""
        from .migrations import migrate

        return migrate(self.connection)
