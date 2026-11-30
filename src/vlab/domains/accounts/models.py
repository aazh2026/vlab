# -*- coding: utf-8 -*-
"""账户 / Accounts.

账户是**持有物的容器**：银行账户、券商账户、房产账户、现金账户。

两条规则
--------
1. **归档不删除历史**。``status`` 从 ``ACTIVE`` 变 ``ARCHIVED`` 只表示"不再活跃"，
   历史交易与历史估值原样保留 —— 账本要能回答"三年前这个账户里有什么"。
2. 账户与它名下的资产必须属于**同一个 household**。这条在存储层用复合外键保证
   （见 ``docs/database/SQLITE_SCHEMA.md``），在领域层用构造函数参数表达。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from ...core.currency import normalize_currency
from ...core.errors import ValidationError

__all__ = ["Account", "ACCOUNT_TYPES", "STATUS_ACTIVE", "STATUS_ARCHIVED"]

ACCOUNT_TYPES = ("bank", "brokerage", "real_estate", "credit", "cash", "other")

STATUS_ACTIVE = "ACTIVE"
STATUS_ARCHIVED = "ARCHIVED"
_ACCOUNT_STATUSES = (STATUS_ACTIVE, STATUS_ARCHIVED)


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("%s 不能为空" % field)
    return value.strip()


@dataclass(frozen=True)
class Account:
    """一个账户。"""

    id: str
    household_id: str
    name: str
    account_type: str
    currency: str
    institution: Optional[str] = None
    status: str = STATUS_ACTIVE
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(self.id, "账户 id"))
        object.__setattr__(
            self, "household_id", _require_text(self.household_id, "household_id")
        )
        object.__setattr__(self, "name", _require_text(self.name, "账户名"))
        at = self.account_type
        if at not in ACCOUNT_TYPES:
            raise ValidationError(
                "未知的账户类型：%r（可选 %s）" % (at, ", ".join(ACCOUNT_TYPES))
            )
        object.__setattr__(self, "account_type", at)
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        if self.status not in _ACCOUNT_STATUSES:
            raise ValidationError("未知的账户状态：%r" % self.status)

    @property
    def is_active(self) -> bool:
        return self.status == STATUS_ACTIVE

    def archive(self) -> "Account":
        """归档。**不删任何历史** —— 只是不再活跃。"""
        return Account(
            id=self.id,
            household_id=self.household_id,
            name=self.name,
            account_type=self.account_type,
            currency=self.currency,
            institution=self.institution,
            status=STATUS_ARCHIVED,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )
