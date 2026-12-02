# -*- coding: utf-8 -*-
"""备份与恢复 / Backup and restore.

用 SQLite 自带的在线备份 API
----------------------------
``Connection.backup()`` 做的是**在线一致性快照** —— 即使有别的连接正在写，
拿到的副本也是一致的（不是把文件复制一遍那样可能拷到半个事务）。

流程
----
1. ``backup_database(src_path, dst_path)`` —— 源库在线快照到目标文件。
2. ``verify_database(path)`` —— ``PRAGMA integrity_check`` + 关键表计数。
3. ``restore_database(backup_path, target_path)`` —— 先把**现有库**备份成
   ``.pre-restore`` 旁挂文件，再把备份恢复进去。

恢复前一定留旁挂文件：恢复本身不可逆，删掉的是用户的账本。
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional

from .database.connection import connect, harden_file_permissions

__all__ = [
    "backup_database",
    "restore_database",
    "verify_database",
    "integrity_check",
    "table_counts",
]


def _open_source(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def backup_database(source_path: str, dest_path: str) -> str:
    """把 ``source_path`` 在线快照到 ``dest_path``。

    返回目标路径。目标已存在会被覆盖（SQLite 的 ``backup()`` 行为）。

    备份文件跟账本一样敏感 —— 落盘后收紧到 ``0600``。
    """
    src = _open_source(source_path)
    try:
        harden_file_permissions(dest_path)
        dst = sqlite3.connect(dest_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    harden_file_permissions(dest_path)
    return dest_path


def restore_database(backup_path: str, target_path: str) -> Optional[str]:
    """用 ``backup_path`` 覆盖 ``target_path``。

    覆盖前把现有库另存为 ``<target>.pre-restore``（可回退路径）。
    返回旁挂文件路径；目标原本不存在时返回 ``None``。
    """
    sidecar: Optional[str] = None
    if os.path.exists(target_path):
        sidecar = target_path + ".pre-restore"
        backup_database(target_path, sidecar)
    backup_database(backup_path, target_path)
    return sidecar


def integrity_check(path: str) -> List[str]:
    """``PRAGMA integrity_check`` 的结果行。空列表 = 没有问题。

    文件根本不是数据库时返回一行说明，而不是抛异常 —— 备份验收要能
    对着坏文件给出结论。
    """
    try:
        conn = _open_source(path)
    except sqlite3.Error as exc:
        return ["file is not a database: %s" % exc]
    try:
        try:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
        except sqlite3.DatabaseError as exc:
            return ["file is not a database: %s" % exc]
        return [r[0] for r in rows]
    finally:
        conn.close()


def table_counts(path: str, tables: Optional[List[str]] = None) -> Dict[str, int]:
    """各表行数（用于校验备份是否完整）。"""
    try:
        conn = _open_source(path)
    except sqlite3.Error:
        return {}
    try:
        names = tables
        if names is None:
            names = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                    " AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
        out: Dict[str, int] = {}
        for name in names:
            try:
                out[name] = int(conn.execute("SELECT COUNT(*) FROM %s" % name).fetchone()[0])
            except sqlite3.Error:
                out[name] = -1
        return out
    except sqlite3.DatabaseError:
        return {}
    finally:
        conn.close()


def verify_database(path: str) -> Dict[str, object]:
    """备份/恢复后的验收：完整性 + 关键表计数。

    返回 ``{"ok": bool, "issues": [...], "counts": {...}}``。
    """
    issues: List[str] = []
    problems = integrity_check(path)
    if problems != ["ok"]:
        issues.extend(problems)
    counts = table_counts(path)
    for required in ("households", "accounts", "assets", "transactions"):
        if required not in counts:
            issues.append("缺少关键表：%s" % required)
        elif counts[required] < 0:
            issues.append("表读不出来：%s" % required)
    return {"ok": not issues, "issues": issues, "counts": counts}


def default_backup_name(prefix: str = "vlab-backup") -> str:
    """带时间戳的备份文件名。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return "%s-%s.db" % (prefix, stamp)
