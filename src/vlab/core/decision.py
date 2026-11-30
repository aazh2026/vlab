# -*- coding: utf-8 -*-
"""策略决策契约 / The strategy decision contract.

为什么要有这一层
----------------
过去策略函数的返回值只有一种含义：**"目标权重"**。
引擎里那一行是：

    w = normalize_weights(weights_fn(d, mview, dview, i) or {}, mat, i)

那个 ``or {}`` 把三件不同的事压成了同一件：

* 返回 ``{}`` —— "我要清仓"（**明确**的清仓）
* 返回 ``None`` —— "我还没想好 / 数据不够"（**不确定**）
* 忘了写 ``return`` —— 于是"忘了"也被当成"我要清仓"

后两种不是第一种。一个策略在预热期返回 ``None``，本意是"先别动"，
结果引擎把它的持仓**全卖了**。这类 bug 不会报错 —— 它只会悄悄改掉
回测数字，然后报告照常生成。

所以这里把决定**显式化**。一个决定只有三种动作：

* :data:`DECISION_HOLD` —— **不动**（这一轮什么都不做）
* :data:`DECISION_REBALANCE` —— **调到目标权重**
* :data:`DECISION_LIQUIDATE` —— **清仓**（全部换成现金）

"还没想好"现在有了自己的名字：``HOLD``。它不再需要借用"清仓"来表达。

旧写法怎么办
------------
权重字典仍然被接受（等价于"按目标权重再平衡"；空字典等价于清仓，
与旧口径一致），但会打一次 ``FutureWarning`` —— 提醒这件事将来会移除。
``None`` **不再**被接受：它同时可能是"没想好"和"忘了写"，引擎没有资格
替用户猜。给它一个错误，比给它一次静默清仓诚实。

一个名字只挂一种量纲
--------------------
``REBALANCE`` 必须带权重，``HOLD`` 与 ``LIQUIDATE`` 必须不带 ——
否则同一个名字又会有两种意思（"再平衡到空"到底算不算清仓？）。
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional

from .errors import ValidationError

__all__ = [
    "DECISION_HOLD",
    "DECISION_REBALANCE",
    "DECISION_LIQUIDATE",
    "DECISION_ACTIONS",
    "StrategyDecision",
    "to_decision",
]

#: 不动：这一轮什么都不做，持仓与现金原样保留。
DECISION_HOLD = "hold"
#: 再平衡：调到给定的目标权重。
DECISION_REBALANCE = "rebalance"
#: 清仓：全部换成现金。
DECISION_LIQUIDATE = "liquidate"

#: 全部合法的动作。
DECISION_ACTIONS = (DECISION_HOLD, DECISION_REBALANCE, DECISION_LIQUIDATE)

_ACTION_ZH = {
    DECISION_HOLD: "不动（保持现状）",
    DECISION_REBALANCE: "再平衡（调到目标权重）",
    DECISION_LIQUIDATE: "清仓（全部换成现金）",
}


@dataclass(frozen=True)
class StrategyDecision:
    """策略在某个调仓日给出的**明确决定**。

    三个动作互斥：

    * ``hold()`` —— 不动。持仓与现金保持不变（现金利息照算，那不是交易）。
    * ``rebalance(weights)`` —— 调到目标权重。权重会被引擎归一化
      （剔除非正权重与当日无价资产，总权重收敛到 <= 1，余下留现金）。
    * ``liquidate()`` —— 清仓，全部换成现金。

    ``reason`` 是**给人看**的一句话（为什么这么决定），不参与相等判断 ——
    同一个决定可以有不同的解释，但它们是同一个决定。
    """

    action: str
    weights: Dict[str, float] = field(default_factory=dict)
    reason: str = field(default="", compare=False)

    def __post_init__(self) -> None:
        if self.action not in DECISION_ACTIONS:
            raise ValidationError(
                "未知的决策动作：{0!r}（合法动作：{1}）".format(
                    self.action, "、".join(DECISION_ACTIONS)))
        if not isinstance(self.weights, Mapping):
            raise ValidationError(
                "决策的权重必须是映射（代码 → 权重），收到 {0!r}".format(
                    type(self.weights).__name__))
        clean: Dict[str, float] = {}
        for code, weight in self.weights.items():
            if not isinstance(code, str):
                raise ValidationError(
                    "权重的键必须是资产代码字符串，收到 {0!r}".format(code))
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise ValidationError(
                    "权重必须是数字（{0} 的权重是 {1!r}）".format(code, weight))
            value = float(weight)
            if math.isnan(value) or math.isinf(value):
                raise ValidationError(
                    "权重必须是有限数（{0} 的权重是 {1!r}）".format(code, weight))
            clean[code] = value
        # 冻结的 dataclass 也能就地改一次（构造期），让这个对象自洽。
        object.__setattr__(self, "weights", clean)
        if self.action == DECISION_REBALANCE and not clean:
            raise ValidationError(
                "REBALANCE 必须给出目标权重；要清仓请显式用 LIQUIDATE"
                "（'再平衡到空'和'清仓'是两件事，不能共用一个名字）。")
        if self.action in (DECISION_HOLD, DECISION_LIQUIDATE) and clean:
            raise ValidationError(
                "{0} 不接受目标权重（{1}）；"
                "要调仓请用 REBALANCE。".format(
                    self.action, "、".join(sorted(clean))))

    # ---- 三个构造器 ----
    @classmethod
    def hold(cls, reason: str = "") -> "StrategyDecision":
        """这一轮**不动**。"""
        return cls(DECISION_HOLD, {}, reason)

    @classmethod
    def rebalance(cls, weights: Mapping[str, float],
                  reason: str = "") -> "StrategyDecision":
        """调到给定的目标权重。"""
        return cls(DECISION_REBALANCE, dict(weights or {}), reason)

    @classmethod
    def liquidate(cls, reason: str = "") -> "StrategyDecision":
        """**清仓**，全部换成现金。"""
        return cls(DECISION_LIQUIDATE, {}, reason)

    @property
    def action_zh(self) -> str:
        """动作的中文说明（面板与报告用）。"""
        return _ACTION_ZH.get(self.action, self.action)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "action_zh": self.action_zh,
            "weights": dict(self.weights),
            "reason": self.reason,
        }


#: 旧写法（直接返回权重字典）只提醒一次 —— 一个回测要跑几百次调仓。
#: 这里不自己做"只警告一次"的开关：Python 的默认过滤器本来就按
#: "同一处代码 + 同一段消息"去重，所以同一个回测里只会看到一次，
#: 而测试可以用 ``warnings.catch_warnings`` + ``simplefilter("always")``
#: 稳定地把它抓出来。
_LEGACY_MESSAGE = (
    "策略函数直接返回权重字典是**旧写法**，将来会移除："
    "请改用 StrategyDecision.rebalance({...}) / "
    "StrategyDecision.hold() / StrategyDecision.liquidate()。"
    "（旧写法本次仍按'按目标权重再平衡'解释，空字典按'清仓'解释。）"
)


def to_decision(raw: Any, where: str = "") -> StrategyDecision:
    """把策略函数的返回值翻译成一个**明确**的决定。

    * ``StrategyDecision`` —— 原样返回（这就是新契约）。
    * 权重字典 —— 旧写法：非空按"再平衡"解释，空按"清仓"解释（与旧口径一致），
      并打一次 ``FutureWarning``。
    * ``None`` —— **报错**。``None`` 同时可能是"还没想好"和"忘了写"，
      引擎不替用户猜。
    * 其它类型 —— 报错。
    """
    if isinstance(raw, StrategyDecision):
        return raw
    if raw is None:
        suffix = ("（{0}）".format(where)) if where else ""
        raise ValidationError(
            "策略函数返回了 None{suffix} —— None 不再等于'清仓'。"
            "请显式声明决定：StrategyDecision.hold()（先不动）/ "
            "StrategyDecision.liquidate()（清仓）/ "
            "StrategyDecision.rebalance({{...}})（调到目标权重）。".format(
                suffix=suffix))
    if isinstance(raw, Mapping):
        # stacklevel=2 → 警告落在**调用方**身上（引擎或用户的策略文件），
        # 而不是落在这个工具函数里 —— 用户要看到的是"你的策略文件在这里"。
        warnings.warn(_LEGACY_MESSAGE, FutureWarning, stacklevel=2)
        if not raw:
            return StrategyDecision.liquidate(
                reason="旧写法：空权重字典（按旧口径解释为清仓）")
        return StrategyDecision.rebalance(
            raw, reason="旧写法：直接返回权重字典")
    suffix = ("（{0}）".format(where)) if where else ""
    raise ValidationError(
        "策略函数返回了无法识别的类型：{0}{suffix}。"
        "应返回 StrategyDecision 或权重字典。".format(
            type(raw).__name__, suffix=suffix))
