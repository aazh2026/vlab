# -*- coding: utf-8 -*-
"""领域模型 / Domain models —— 财富账本的"业务规则"层。

这一层**只描述业务**，不碰数据库、不碰网络、不碰文件系统：

* :mod:`vlab.domains.wealth` —— 财富主体、资产负债表、快照、账本规则
* :mod:`vlab.domains.accounts` —— 账户
* :mod:`vlab.domains.assets` —— 资产分类、金融产品、资产档案
* :mod:`vlab.domains.holdings` —— 持仓（**投影**，不是事实来源）
* :mod:`vlab.domains.transactions` —— 交易与现金流
* :mod:`vlab.domains.liabilities` —— 负债、余额快照、还款计划
* :mod:`vlab.domains.valuation` —— 估值、行情、数据源

依赖方向：领域层依赖 :mod:`vlab.core`（值对象），**反过来不成立**。
"""
from __future__ import annotations

__all__ = [
    "accounts",
    "assets",
    "holdings",
    "liabilities",
    "transactions",
    "valuation",
    "wealth",
]
