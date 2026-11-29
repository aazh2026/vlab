# -*- coding: utf-8 -*-
"""动量轮动示例策略 / Momentum rotation example strategy.

为什么它住在库里
----------------
``examples/momentum_rotation.py`` 是给用户看的"自己写策略"的样例，
而 README 里那段"实测一个动量轮动策略"必须与
``vlab validate examples/momentum_rotation.py`` 的真实输出**逐字一致**。

如果两份实现各写各的，README 里的数字就会和命令输出对不上 ——
这正是本项目反复栽的坑（手抄的快照会漂）。
所以这里是**唯一权威实现**，示例文件与构建期计算都从它取。

用法::

    from vlab.momentum import make_weights_fn, weights_fn

    # 默认（lookback=60）
    weights_fn(date, mat, dates, index)

    # 参数扫描：工厂按参数字典构造权重函数
    from vlab.validate import parameter_sweep
    sweep = parameter_sweep(lambda p: make_weights_fn(**p), SWEEP_GRID, mat, dates)

策略逻辑
--------
按 ``lookback`` 日动量排序，取前 ``N_TOP`` 只风险资产等权，
其余权重放一只债券 ETF。逻辑刻意保持简单 —— 它的价值不在策略本身，
而在**能被参数搜索证伪**。
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence

#: 参与动量排序的风险资产
RISK: List[str] = [
    "sh510300", "sh512890", "sh512800", "sh513100",
    "usSPY.OQ", "usXLF.OQ", "usQQQ.OQ", "sh518880",
]
#: 债券 ETF（承接风险资产之外的权重）
BOND: str = "sh511010"
#: 默认回看窗口（交易日）
LOOKBACK: int = 60
#: 持有的风险资产只数
N_TOP: int = 3
#: 债券仓位
BOND_W: float = 0.10

#: 参数搜索网格 —— README 里的"三组参数"就是它
SWEEP_GRID: List[Dict] = [
    {"lookback": 20},
    {"lookback": 60},
    {"lookback": 120},
]


def make_weights_fn(
    lookback: int = LOOKBACK,
    risk: Optional[Sequence[str]] = None,
    bond: str = BOND,
    n_top: int = N_TOP,
    bond_w: float = BOND_W,
) -> Callable[[str, Dict, Sequence, int], Dict[str, float]]:
    """构造一个动量轮动权重函数。

    参数化是必需的：``vlab.validate.parameter_sweep`` 需要一个
    **按参数字典构造权重函数**的工厂，才能在网格上搜索。
    """

    def weights_fn(date, mat, dates, index):
        if index < lookback:
            return {}
        scored = []
        for c in (risk if risk is not None else RISK):
            col = mat.get(c)
            if col is None:
                continue
            a, b = col[index], col[index - lookback]
            if a is None or b is None or b <= 0:
                continue
            scored.append((a / b - 1.0, c))
        if not scored:
            return {}
        scored.sort(reverse=True)
        out = {c: (1.0 - bond_w) / n_top for _, c in scored[:n_top]}
        out[bond] = bond_w
        return out

    return weights_fn


#: 默认权重函数（lookback=60），示例文件与 CLI 都用它
weights_fn = make_weights_fn()
