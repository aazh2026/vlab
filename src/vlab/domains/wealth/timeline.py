# -*- coding: utf-8 -*-
"""双时间轴：当时看到的，与现在重算的。

两个时间轴
----------
* **valid_at（事实描述的是哪一刻的世界）** —— 估值日、交易日、负债余额日。
* **recorded_at（我们是什么时候知道的）** —— 录入或修订的时刻。

一个事实有两个时间，于是"历史"就有两个读法：

* **Actual（当时的账）** —— 只用 ``recorded_at <= known_at`` 的事实，
  读 ``valid_at <= as_of`` 的那一段。回答："在 ``known_at`` 那天，
  我们认为 ``as_of`` 那天的净资产是多少？"
* **Restated（现在重算的）** —— 用今天知道的全部事实
  （``recorded_at <= now``），读 ``valid_at <= as_of``。
  回答："用今天的认知重算，``as_of`` 那天的净资产是多少？"

两者的差 = **后补的修订**（restatement）。差多少必须能算出来、能看见 ——
一份"历史报表"如果分不清"当时就是这么算的"和"今天回头改的"，
它就既不能用于复盘，也不能用于对账。

选择规则
--------
* 同一 ``method`` 内：取 ``valid_at`` 最新、``recorded_at`` 最新那条。
* 不同 ``method`` 之间：**人工 > 行情 > 模型** —— 与
  :func:`vlab.domains.valuation.models.select_valuation` 同一条规矩：
  **自动估值不得覆盖用户人工估值。**
  所以一条后补的行情修订，**盖不过**当时的人工估价 ——
  这不是 bug，是"人说了算"这条纪律的代价，代价要写在纸上。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from ...core.errors import ValidationError
from ..valuation.models import (
    DEFAULT_PRIORITY,
    VALUATION_METHOD_MANUAL,
)

__all__ = [
    "VIEW_ACTUAL",
    "VIEW_RESTATED",
    "HistoricalFact",
    "FactSelection",
    "select_fact",
    "select_facts",
    "compare_views",
]

VIEW_ACTUAL = "actual"
VIEW_RESTATED = "restated"

_MIN = datetime.min


@dataclass(frozen=True)
class HistoricalFact:
    """一条带双时间的事实（估值、负债余额、行情都长这样）。"""

    subject_id: str
    valid_at: date
    recorded_at: Optional[datetime] = None
    amount: Decimal = Decimal(0)
    currency: str = "CNY"
    method: str = VALUATION_METHOD_MANUAL
    quality_status: str = "OK"
    source_id: Optional[str] = None
    fact_id: Optional[str] = None

    def __post_init__(self) -> None:
        if not isinstance(self.subject_id, str) or not self.subject_id.strip():
            raise ValidationError("subject_id 不能为空")
        if not isinstance(self.valid_at, date):
            raise ValidationError("valid_at 必须是日期：%r" % (self.valid_at,))
        if not isinstance(self.amount, Decimal):
            object.__setattr__(self, "amount", Decimal(str(self.amount)))
        if self.recorded_at is None:
            # 录入时间未知 = 最早知道 —— 任何"当时"都看得见它。
            object.__setattr__(self, "recorded_at", _MIN)

    @property
    def sort_key(self):
        return (self.valid_at, self.recorded_at)


def select_fact(
    facts: Sequence[HistoricalFact],
    as_of: date,
    known_at: Optional[datetime] = None,
    priority: Sequence[str] = DEFAULT_PRIORITY,
) -> Optional[HistoricalFact]:
    """选出"在 ``known_at`` 那天、针对 ``as_of`` 那天"该用的那条事实。

    ``known_at=None`` 表示"用今天知道的全部事实"（即 Restated 视图）。
    找不到候选时返回 ``None`` —— **不许用 0 代替**。
    """
    visible = [
        f
        for f in facts
        if f.valid_at <= as_of and (known_at is None or f.recorded_at <= known_at)
    ]
    if not visible:
        return None
    by_method: Dict[str, HistoricalFact] = {}
    for fact in visible:
        current = by_method.get(fact.method)
        if current is None or fact.sort_key > current.sort_key:
            by_method[fact.method] = fact
    for method in priority:
        if method in by_method:
            return by_method[method]
    # 优先级里没有的 method：退到"最新 valid_at、最新 recorded_at"那条。
    return max(by_method.values(), key=lambda f: f.sort_key)


@dataclass(frozen=True)
class FactSelection:
    """同一件事，在两个视图下各是什么。"""

    subject_id: str
    actual: Optional[HistoricalFact]
    restated: Optional[HistoricalFact]
    currency: str = "CNY"

    @property
    def was_restated(self) -> bool:
        """今天知道的数字，和当时知道的，不一样。"""
        if self.actual is None or self.restated is None:
            return False
        return (
            self.actual.amount != self.restated.amount
            or self.actual.fact_id != self.restated.fact_id
        )

    @property
    def difference(self) -> Decimal:
        """Restated − Actual（同一币种才可比）。"""
        if self.actual is None or self.restated is None:
            return Decimal(0)
        if self.actual.currency != self.restated.currency:
            # 币种不同就没法直接相减 —— 差 0 不是"没变"，是"没法比"。
            return Decimal(0)
        return self.restated.amount - self.actual.amount

    def to_dict(self) -> Dict[str, object]:
        return {
            "subject_id": self.subject_id,
            "actual_amount": None if self.actual is None else str(self.actual.amount),
            "restated_amount": None if self.restated is None else str(self.restated.amount),
            "currency": self.currency,
            "was_restated": self.was_restated,
            "difference": str(self.difference),
        }


def select_facts(
    facts: Sequence[HistoricalFact],
    as_of: date,
    known_at: Optional[datetime] = None,
    priority: Sequence[str] = DEFAULT_PRIORITY,
) -> Dict[str, FactSelection]:
    """按 subject 分组，两个视图各选一次。"""
    grouped: Dict[str, List[HistoricalFact]] = {}
    for fact in facts:
        grouped.setdefault(fact.subject_id, []).append(fact)
    out: Dict[str, FactSelection] = {}
    for subject_id, items in grouped.items():
        actual = select_fact(items, as_of, known_at, priority)
        restated = select_fact(items, as_of, None, priority)
        currency = (actual or restated).currency if (actual or restated) else "CNY"
        out[subject_id] = FactSelection(
            subject_id=subject_id,
            actual=actual,
            restated=restated,
            currency=currency,
        )
    return out


def compare_views(
    facts: Sequence[HistoricalFact],
    as_of: date,
    known_at: datetime,
    priority: Sequence[str] = DEFAULT_PRIORITY,
) -> Dict[str, object]:
    """把两个视图的差摆出来。

    返回 ``{"as_of", "known_at", "selections", "n_restated", "total_difference"}``。
    ``total_difference`` 只累加**币种相同**的那些差 —— 不同币种不硬凑。
    """
    selections = select_facts(facts, as_of, known_at, priority)
    restated_ids = [sid for sid, sel in selections.items() if sel.was_restated]
    total = Decimal(0)
    for sel in selections.values():
        if sel.actual is None or sel.restated is None:
            continue
        if sel.actual.currency != sel.restated.currency:
            continue
        total += sel.difference
    return {
        "as_of": as_of,
        "known_at": known_at,
        "selections": selections,
        "n_restated": len(restated_ids),
        "restated_ids": restated_ids,
        "total_difference": total,
    }
