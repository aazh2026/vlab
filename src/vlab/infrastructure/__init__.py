# -*- coding: utf-8 -*-
"""基础设施层 / Infrastructure layer.

这一层是**唯一**允许碰 SQLite、文件系统、网络的地方。

分层规则见 ``docs/architecture/MODULE_BOUNDARIES.md``：

* 领域层（``vlab.domains``）不认识数据库，也不认识 sqlite3。
* 计算引擎不认识数据库。
* Web 路由不写 SQL。

放在这里的都是"外部世界的适配器"：数据库连接、迁移、仓储、备份。
"""
from __future__ import annotations

__all__ = ["database"]
