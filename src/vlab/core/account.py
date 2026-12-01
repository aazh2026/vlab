# -*- coding: utf-8 -*-
"""账户状态：回测引擎的输入，也是它的输出。

为什么要有这个类型
------------------
以前"账户里有什么"只活在 :func:`vlab.engine.backtest` 的两个局部变量里
（``cash`` 和 ``pos``），出了函数就没了。于是**滚动前推**只能"每个折用
该参数把完整历史重跑一遍，再把样本外那段切出来"—— 每一折的起始仓位
来自"该参数在全部历史里的模拟"，而不是上一折真的执行完留下来的持仓；
而且每折都拿样本外第一天的净值当归一化基准，**切换边界的第一日收益
被凭空丢掉**。

把账户状态变成一个**可以传进传出的对象**，这两件事才能修：
状态进得去，出得来。

持仓记的是**份额**不是市值
-------------------------
市值会随价格每天变；份额不会。一个账户"持有 1000 份沪深 300 ETF"是
事实，"持有 8 万元的沪深 300 ETF"不是 —— 后者每天都不一样。跨折继承
状态时必须继承**份额**，否则"昨天的持仓"和"今天的持仓"就混成了一团。

这个模块只依赖标准库，不认识数据库、不认识行情、不认识策略。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional

from .errors import ValidationError

__all__ = ["AccountState"]


@dataclass(frozen=True)
class AccountState:
    """某一时刻的账户：现金 + 持仓（份额）。

    参数
    ----
    cash
        现金余额（本位币）。
    positions
        持仓：``{标的代码: 份额数}``。**份额不是市值。**

    例子
    ----
    >>> st = AccountState(cash=1_000_000.0, positions={"sh510300": 1000.0})
    >>> st.cash
    1000000.0
    >>> st.positions["sh510300"]
    1000.0

    它是**不可变**的：传给引擎之后，引擎在自己的副本上改，不会回头
    改掉调用方手里的那个对象（调用方要拿"新的状态"，用 :meth:`with_cash`
    / :meth:`with_positions` 或直接构造新的）。
    """

    cash: float
    positions: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        cash = self.cash
        if isinstance(cash, bool) or not isinstance(cash, (int, float)):
            raise ValidationError("账户现金必须是数字（收到 {0!r}）".format(cash))
        cash = float(cash)
        if not math.isfinite(cash):
            raise ValidationError(
                "账户现金必须是有限数（收到 {0!r}）".format(self.cash))
        if cash < 0:
            raise ValidationError(
                "账户现金不能是负数（收到 {0}）—— 那是欠款，不是账户".format(cash))

        raw = self.positions
        if raw is None:
            raw = {}
        if not isinstance(raw, Mapping):
            raise ValidationError(
                "账户持仓必须是映射 {{代码: 份额}}（收到 {0!r}）".format(type(raw).__name__))
        pos: Dict[str, float] = {}
        for code, qty in dict(raw).items():
            if not isinstance(code, str) or not code:
                raise ValidationError(
                    "持仓的键必须是标的代码字符串（收到 {0!r}）".format(code))
            if isinstance(qty, bool) or not isinstance(qty, (int, float)):
                raise ValidationError(
                    "持仓 {0} 的份额必须是数字（收到 {1!r}）".format(code, qty))
            qty = float(qty)
            if not math.isfinite(qty):
                raise ValidationError(
                    "持仓 {0} 的份额必须是有限数（收到 {1!r}）".format(code, qty))
            if qty < 0:
                raise ValidationError(
                    "持仓 {0} 的份额不能是负数（收到 {1}）—— 那是卖空，不是账户"
                    .format(code, qty))
            if qty == 0.0:
                # 0 份不是持仓：留着它会让"账户里有什么"多一份噪声。
                continue
            pos[code] = qty

        object.__setattr__(self, "cash", cash)
        object.__setattr__(self, "positions", pos)

    # -- 读 ---------------------------------------------------------------
    def equity(self, mat: Dict[str, Any], i: int) -> float:
        """按第 ``i`` 天的收盘价算账户总市值。

        某个标的当天没有价（未上市 / 缺数据）时按 **0** 计 —— 与回测
        主循环的口径一致：那天你没法卖它，它就既不涨也不跌。
        """
        total = float(self.cash)
        for code, qty in self.positions.items():
            col = mat.get(code)
            if not col or i >= len(col):
                continue
            px = col[i]
            if px is None:
                continue
            total += float(qty) * float(px)
        return total

    def to_dict(self) -> Dict[str, Any]:
        """可序列化的形式（报告、测试、落库都用它）。"""
        return {"cash": self.cash, "positions": dict(self.positions)}

    def shares(self, code: str) -> float:
        """某个标的持了多少份（没有就是 0）。"""
        return float(self.positions.get(code, 0.0))

    # -- 写（返回新对象，不改原来的） --------------------------------------
    def with_cash(self, cash: float) -> "AccountState":
        return AccountState(cash=cash, positions=dict(self.positions))

    def with_positions(self, positions: Mapping[str, float]) -> "AccountState":
        return AccountState(cash=self.cash, positions=positions)

    def position_value(self, mat: Dict[str, Any], i: int) -> float:
        """持仓市值合计（不含现金）。"""
        return self.equity(mat, i) - self.cash
