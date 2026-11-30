# -*- coding: utf-8 -*-
"""两条价格曲线的"像不像" —— 代理质量的风险侧指标。

为什么要有这一层
----------------
长期收益接近，**不等于**风险特征接近。两条曲线可以有一样的年化收益，
却有不同的波动、回撤和极端市场表现。对一个以控制回撤为目标的回测来说，
后者更要命：代理把上市前的历史接进来，接进来的那段如果"跌起来不一样"，
那回撤就是假的。

所以这里算的不只是"差多少"（跟踪误差），还有"怎么一起动"：

* **年化跟踪误差** —— 围绕平均差多少（离散程度）
* **收益率相关性** —— 涨跌方向是不是一致
* **Beta** —— 风险暴露是不是一致（1.0 = 一样大）
* **下行 Beta** —— 跌的时候是不是一起跌、跌得一样多
* **最大回撤差异** —— 极端风险是不是一致
* **滚动收益偏差** —— 有没有阶段性失效（1 年滚动收益的最大背离）
* **尾部相关性** —— 危机里还能不能当代理

口径只有这一份
--------------
这些数**全部**从"同一天的两条收盘价"算起，不许在别处再实现一遍。
算不出来的时候一律返回 ``None`` —— "算不出来"和"等于零"是两回事，
把两者混为一谈，报告就会把"没数据"说成"没问题"。
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

__all__ = [
    "TRADING_DAYS_PER_YEAR",
    "compare",
    "correlation",
    "daily_returns",
    "downside_beta",
    "max_drawdown",
    "ols_beta",
    "return_correlation",
    "rolling_return_gap",
    "tail_correlation",
    "tracking_error_annual",
]

#: 一年的交易日数（年化用的口径，跟回测引擎一致）
TRADING_DAYS_PER_YEAR = 252


def daily_returns(series: Dict[str, float]) -> Dict[str, float]:
    """收盘价序列 → 日收益率序列（按日期排序，跳过首日）。"""
    dates = sorted(series)
    out: Dict[str, float] = {}
    for prev, cur in zip(dates, dates[1:]):
        p0, p1 = series[prev], series[cur]
        if not p0 or not p1 or p0 <= 0 or p1 <= 0:
            continue
        out[cur] = p1 / p0 - 1.0
    return out


def _paired(a: Dict[str, float], b: Dict[str, float],
            start: Optional[str] = None) -> List[Tuple[float, float]]:
    """两条序列在同一天上的取值对（a 在前，b 在后）。"""
    out: List[Tuple[float, float]] = []
    for d in sorted(set(a) & set(b)):
        if start and d < start:
            continue
        out.append((a[d], b[d]))
    return out


def correlation(xs: Sequence[float], ys: Sequence[float]) -> Optional[float]:
    """皮尔逊相关系数；样本不足或方差为 0 时给不出 → ``None``。"""
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / math.sqrt(sxx * syy)


def ols_beta(ys: Sequence[float], xs: Sequence[float]) -> Optional[float]:
    """``y = a + b·x`` 的斜率 b（用 y 对 x 回归）。"""
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / sxx


def downside_beta(ys: Sequence[float], xs: Sequence[float]) -> Optional[float]:
    """下行 Beta：只在**基准跌**的日子里回归（跌的时候风险暴露一样吗）。"""
    pairs = [(x, y) for x, y in zip(xs, ys) if x < 0]
    if len(pairs) < 3:
        return None
    xs2 = [p[0] for p in pairs]
    ys2 = [p[1] for p in pairs]
    return ols_beta(ys2, xs2)


def max_drawdown(series: Dict[str, float]) -> Optional[float]:
    """最大回撤（负数，比例）。序列太短或价格非正时给不出 → ``None``。"""
    dates = sorted(series)
    if len(dates) < 2:
        return None
    peak = None
    worst = 0.0
    seen = False
    for d in dates:
        price = series[d]
        if not price or price <= 0:
            continue
        seen = True
        if peak is None or price > peak:
            peak = price
        dd = price / peak - 1.0
        if dd < worst:
            worst = dd
    return worst if seen else None


def rolling_return(series: Dict[str, float], window: int) -> Dict[str, float]:
    """滚动窗口收益（按**交易日**数算，不是日历天）。"""
    dates = sorted(series)
    out: Dict[str, float] = {}
    for i in range(window, len(dates)):
        p0, p1 = series[dates[i - window]], series[dates[i]]
        if not p0 or not p1 or p0 <= 0 or p1 <= 0:
            continue
        out[dates[i]] = p1 / p0 - 1.0
    return out


def rolling_return_gap(a: Dict[str, float], b: Dict[str, float],
                       window: int = TRADING_DAYS_PER_YEAR
                       ) -> Tuple[Optional[float], Optional[float]]:
    """滚动收益的最大背离与平均背离（阶段性失效的证据）。

    返回 ``(max_gap, mean_gap)``；样本不足时给 ``None``。
    """
    ra = rolling_return(a, window)
    rb = rolling_return(b, window)
    gaps = []
    for d in sorted(set(ra) & set(rb)):
        gaps.append(abs(ra[d] - rb[d]))
    if not gaps:
        return None, None
    return max(gaps), sum(gaps) / len(gaps)


def tail_correlation(xs: Sequence[float], ys: Sequence[float],
                     tail: float = 0.05) -> Optional[float]:
    """尾部相关性：只取基准最差的那 ``tail`` 比例的日子算相关。

    问的是"危机里它还算不算数" —— 全样本相关高不代表暴跌时一起跌。
    """
    n = len(xs)
    if n < 20 or n != len(ys):
        return None
    order = sorted(range(n), key=lambda i: xs[i])
    k = max(3, int(round(n * tail)))
    picked = order[:k]
    return correlation([xs[i] for i in picked], [ys[i] for i in picked])


def tracking_error_annual(residuals: Sequence[float]) -> Optional[float]:
    """**日收益差**的标准差年化（跟踪误差）。样本不足两个点 → ``None``。

    入参是**逐日**的超额收益差（跟随 − 基准），**不是**水平差 ——
    拿水平差（累积的对数比）乘 √252 年化，量纲不对，会给出差几倍的数。
    跟踪误差只有这一个来源；别的地方再算一遍，报告里就会出现两个
    名字相同、数值不同的"跟踪误差"。
    """
    n = len(residuals)
    if n < 2:
        return None
    mean = sum(residuals) / n
    var = sum((r - mean) ** 2 for r in residuals) / (n - 1)
    return math.sqrt(var) * math.sqrt(float(TRADING_DAYS_PER_YEAR))


def compare(etf_px: Dict[str, float], proxy_px: Dict[str, float],
            start: Optional[str] = None) -> Dict:
    """两条价格曲线的风险侧对照表。

    ``etf_px`` / ``proxy_px`` 都是 ``{日期: 收盘价}``；``start`` 之后才算
    （重叠窗口）。返回的每个键都可能是 ``None`` —— 那表示"算不出来"，
    不是"没问题"。
    """
    dates = sorted(set(etf_px) & set(proxy_px))
    if start:
        dates = [d for d in dates if d >= start]
    a = {d: etf_px[d] for d in dates}
    b = {d: proxy_px[d] for d in dates}

    ra = daily_returns(a)
    rb = daily_returns(b)
    common = sorted(set(ra) & set(rb))
    xs = [rb[d] for d in common]   # 基准（代理）
    ys = [ra[d] for d in common]   # 跟随（ETF）

    dd_a = max_drawdown(a)
    dd_b = max_drawdown(b)
    max_gap, mean_gap = rolling_return_gap(a, b)

    return {
        "n_days": len(common),
        "tracking_error_annual": tracking_error_annual(
            [y - x for x, y in zip(xs, ys)]),
        "return_correlation": correlation(xs, ys),
        "beta": ols_beta(ys, xs),
        "downside_beta": downside_beta(ys, xs),
        "max_drawdown_etf": dd_a,
        "max_drawdown_proxy": dd_b,
        "max_drawdown_difference": (None if dd_a is None or dd_b is None
                                    else abs(dd_a - dd_b)),
        "rolling_return_max_gap": max_gap,
        "rolling_return_mean_gap": mean_gap,
        "tail_correlation": tail_correlation(xs, ys),
    }
