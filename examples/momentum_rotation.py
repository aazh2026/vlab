# -*- coding: utf-8 -*-
"""示例：动量轮动策略 / Example: momentum rotation.

用法 / Usage::

    PYTHONPATH=src python3 -m vlab validate examples/momentum_rotation.py

策略契约
--------
必须定义 ``weights_fn(date, mat, dates, index) -> StrategyDecision``。

三种动作，三选一（``vlab.core.decision.StrategyDecision``）：

* ``hold()`` —— **不动**。这一轮什么都不做。
* ``rebalance({...})`` —— 调到给定的目标权重。
* ``liquidate()`` —— **清仓**，全部换成现金。

为什么"不动"必须单独写出来：过去引擎写的是 ``weights_fn(...) or {}``，
于是"还没想好"（返回 None）、"清仓"（返回 {}）、"忘了写 return"
三件事被压成同一件 —— 预热期返回 None，结果引擎把持仓全卖了。
现在每个动作有自己的名字。

诚实性约束
----------
* ``mat`` 只能读到 ``[0, index]``。读未来数据会抛
  ``vlab.guard.LookAheadError`` —— 这是故意的。
* ``index`` 之前的日期在本函数里**不可见**。需要回看窗口的策略
  （如 60 日动量）请让引擎从更早的起点跑，``vlab validate`` 会自动
  在完整历史上运行再切分指标。

关于这份实现
------------
除了一行 import（``StrategyDecision``），这里是**故意写成自包含**的：
它是给读者抄的模板 —— 你的策略文件只需要一个 ``weights_fn``，
不需要认识 vlab 的其它内部结构。

库里的 ``vlab.momentum`` 有一份等价实现（构建期算参数搜索时用）。
两份代码由 ``tests/test_regressions.py`` 的对拍测试锁住：
改了这里而忘了改那里，测试会红。
"""
from vlab.core.decision import StrategyDecision

RISK = ["sh510300", "sh512890", "sh512800", "sh513100",
        "usSPY.OQ", "usXLF.OQ", "usQQQ.OQ", "sh518880"]
BOND = "sh511010"
LOOKBACK = 60
N_TOP = 3
BOND_W = 0.10


def weights_fn(date, mat, dates, index):
    if index < LOOKBACK:
        # 预热期：**不动**（不是清仓）。
        return StrategyDecision.hold(
            reason="预热期：还凑不满 {0} 天".format(LOOKBACK))
    scored = []
    for c in RISK:
        col = mat.get(c)
        if col is None:
            continue
        a, b = col[index], col[index - LOOKBACK]
        if a is None or b is None or b <= 0:
            continue
        scored.append((a / b - 1.0, c))
    if not scored:
        # 一只都算不出来：**不动**（还没想好就别动）。
        return StrategyDecision.hold(reason="没有一只资产算得出动量")
    scored.sort(reverse=True)
    out = {c: (1.0 - BOND_W) / N_TOP for _, c in scored[:N_TOP]}
    out[BOND] = BOND_W
    return StrategyDecision.rebalance(out, reason="动量轮动")
