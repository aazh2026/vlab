# -*- coding: utf-8 -*-
"""绩效指标计算 / Performance metrics.

所有函数均为纯函数，无状态，便于单元测试与复用。

约定
----
* 所有 ``rate`` 类指标返回**小数**（0.0838 表示 8.38%）。
* 交易日数按 A 股惯例取 244 天/年。
* 无风险利率默认 1.8%（中国货币 ETF 附近），可通过参数覆盖。
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .core.errors import ValidationError

TRADING_DAYS = 244
DEFAULT_RF = 0.018


def _clean(equity: Sequence[float]) -> List[float]:
    """整理净值序列：丢掉缺失，**保留 0**，遇到非有限数就报错。

    为什么要改
    ----------
    以前这里是 ``[x for x in equity if x is not None and x > 0]`` ——
    非正价与 NaN 一起被悄悄丢掉。后果是**两个不可能同时为真的数字**：
    NaN 被丢掉后曲线少了一段，CAGR 报成 ``1.21e+15``、最大回撤报成
    ``0.0``。数字看着"正常"，其实全是垃圾。

    现在的口径：

    * ``None``（那天没有估值）→ 丢掉（它本来就不该出现在净值曲线里）；
    * **0 → 保留**：0 的意思是"归零了"，把它丢掉等于假装那一段不存在；
      保留下来，CAGR 是 ``-100%``、最大回撤是 ``-100%``，这才是真的；
    * **NaN / Inf → 报错**（``ValidationError``）：非有限数永远不是"合法结果"，
      它只说明上游递进来了坏数据。

    引擎入口（``vlab.engine.backtest``）会先做一遍矩阵校验，所以正常路径
    根本走不到这里抛错；这里是**最后一道闸**。
    """
    out: List[float] = []
    for index, x in enumerate(equity):
        if x is None:
            continue
        value = float(x)
        if math.isnan(value) or math.isinf(value):
            raise ValidationError(
                "净值序列第 {0} 个点不是有限数（{1}）—— "
                "这不是'算不出来'，是上游递进来了坏数据".format(index, value)
            )
        out.append(value)
    return out


def _finite(equity: Sequence[float]) -> List[float]:
    """净值序列里的数必须都是有限数。

    与 :func:`_clean` 的区别：**不丢任何一点**（下标还要对得上日期），
    只把"不是有限数"这件事变成一声响亮的错误。

    以前 ``max_drawdown`` 用的是 ``[float(x) for x in equity]`` ——
    NaN 一进来，比大小全部为假，回撤就永远是 ``0.0``：
    **一条净值曲线凭空多出一个"从没回撤过"的结论。**
    """
    out: List[float] = []
    for index, x in enumerate(equity):
        value = float(x)
        if math.isnan(value) or math.isinf(value):
            raise ValidationError(
                "净值序列第 {0} 个点不是有限数（{1}）—— "
                "这不是'算不出来'，是上游递进来了坏数据".format(index, value)
            )
        out.append(value)
    return out


def daily_returns(equity: Sequence[float]) -> List[float]:
    """简单日收益率序列。"""
    e = _finite(equity)
    out = []
    for i in range(1, len(e)):
        if e[i - 1] > 0:
            out.append(e[i] / e[i - 1] - 1.0)
    return out


def cagr(equity: Sequence[float], periods_per_year: int = TRADING_DAYS) -> float:
    """复合年化收益率。

    ``equity`` 为净值序列，第一个元素是起点，最后一个是终点。
    """
    e = _clean(equity)
    if len(e) < 2:
        return 0.0
    years = (len(e) - 1) / float(periods_per_year)
    if years <= 0 or e[0] <= 0:
        return 0.0
    return (e[-1] / e[0]) ** (1.0 / years) - 1.0


def volatility(returns: Iterable[float], periods_per_year: int = TRADING_DAYS) -> float:
    """年化波动率（样本标准差）。"""
    r = list(returns)
    if len(r) < 2:
        return 0.0
    mu = sum(r) / len(r)
    var = sum((x - mu) ** 2 for x in r) / (len(r) - 1)
    return math.sqrt(var) * math.sqrt(periods_per_year)


def sharpe(cagr_value: float, vol: float, rf: float = DEFAULT_RF) -> float:
    """夏普比率。波动率为 0 时返回 0。"""
    if vol <= 0:
        return 0.0
    return (cagr_value - rf) / vol


def downside_deviation(
    returns: Iterable[float],
    periods_per_year: int = TRADING_DAYS,
    target: float = 0.0,
) -> float:
    """下行标准差 —— Sortino 的分母。

    对**全部 N 期**取 ``min(r - target, 0)`` 的平方均值再开方：

        TDD = sqrt( (1/N) * Σ min(r_i - target, 0)² ) * sqrt(periods_per_year)

    注意分母是 N（总期数），不是负收益的期数。只在负收益子集内部求标准差，
    衡量的是"亏损那些天之间有多分散"，而不是"每期平均承担多少下行风险"，
    并且会随着亏损天数占比变少而虚高，让 Sortino 系统性低于 Sharpe ——
    同一个组合出现 Sortino < Sharpe，读者第一反应会是公式写错了。
    v1.1.1 及之前就是这个错误（窗口 A 的 Steven 配置：0.82 而非 1.26）。
    """
    r = list(returns)
    if not r:
        return 0.0
    var = sum(min(x - target, 0.0) ** 2 for x in r) / len(r)
    return math.sqrt(var) * math.sqrt(periods_per_year)


def sortino(cagr_value: float, dvol: float, rf: float = DEFAULT_RF) -> float:
    """索提诺比率。"""
    if dvol <= 0:
        return 0.0
    return (cagr_value - rf) / dvol


def max_drawdown(equity: Sequence[float]) -> Tuple[float, Optional[int]]:
    """最大回撤及其发生位置（索引）。

    返回 ``(maxdd, peak_index)``，``maxdd`` 为负小数。
    """
    mdd, peak_idx, _trough_idx = max_drawdown_peak_trough(equity)
    return mdd, peak_idx


def max_drawdown_peak_trough(
    equity: Sequence[float],
) -> Tuple[float, Optional[int], Optional[int]]:
    """最大回撤，以及它的**峰值点**和**谷底点**下标。

    回报 ``(maxdd, peak_index, trough_index)``。谷底点是净值相对前高跌得最深的
    那一天 —— 也就是"最大回撤发生在什么时候"这个问题的答案。
    峰值点只是那一段回撤的起点。两者不是同一天，别混用：
    ``max_drawdown()`` 历史上只返回峰值下标，早期代码把它当成"谷底"显示，
    于是面板把回撤起点标成了回撤底部。
    """
    e = _finite(equity)
    if not e:
        return 0.0, None, None
    peak = e[0]
    mdd = 0.0
    peak_idx: Optional[int] = None
    trough_idx: Optional[int] = None
    cur_peak_idx = 0
    for i, v in enumerate(e):
        if v > peak:
            peak = v
            cur_peak_idx = i
        dd = v / peak - 1.0 if peak > 0 else 0.0
        if dd < mdd:
            mdd = dd
            peak_idx = cur_peak_idx
            trough_idx = i
    return mdd, peak_idx, trough_idx


def drawdown_series(equity: Sequence[float]) -> List[float]:
    """逐点回撤序列（相对历史最高净值）。"""
    e = _finite(equity)
    out: List[float] = []
    peak = None
    for v in e:
        peak = v if peak is None else max(peak, v)
        out.append(v / peak - 1.0 if peak > 0 else 0.0)
    return out


def drawdown_periods(
    equity: Sequence[float],
    dates: Optional[Sequence[str]] = None,
    top: int = 5,
) -> List[Dict]:
    """定位最大的若干段回撤区间。

    每段包含 ``peak_date`` / ``trough_date`` / ``depth`` / ``recovery_date``
    / ``length_days``。未收复的底部回撤 ``recovery_date`` 为 ``None``。
    """
    e = _finite(equity)
    n = len(e)
    if n < 2:
        return []

    # 找出所有"尚未收复前高"的极值区间
    periods: List[Dict] = []
    peak = e[0]
    peak_i = 0
    trough = e[0]
    trough_i = 0
    in_dd = False

    for i in range(1, n):
        if e[i] >= peak:
            if in_dd:
                periods.append(_mk_period(peak_i, trough_i, i, dates, e))
                in_dd = False
            peak = e[i]
            peak_i = i
            trough = e[i]
            trough_i = i
        else:
            in_dd = True
            if e[i] < trough:
                trough = e[i]
                trough_i = i
    if in_dd:
        periods.append(_mk_period(peak_i, trough_i, None, dates, e))

    # depth 必须在排序前算好，否则会按 0.0 排序并截断出"最浅的若干段"
    for p in periods:
        pv = e[p["_peak_i"]]
        tv = e[p["_trough_i"]]
        p["depth"] = (tv / pv - 1.0) if pv > 0 else 0.0
        p.pop("_peak_i", None)
        p.pop("_trough_i", None)
    periods.sort(key=lambda p: p["depth"])
    return periods[:top]


def _mk_period(peak_i: int, trough_i: int, rec_i: Optional[int],
               dates: Optional[Sequence[str]], equity: Sequence[float]) -> Dict:
    def dt(i: Optional[int]) -> Optional[str]:
        if i is None or dates is None:
            return None
        return dates[i] if 0 <= i < len(dates) else None

    return {
        "peak_date": dt(peak_i),
        "trough_date": dt(trough_i),
        "recovery_date": dt(rec_i),
        "depth": 0.0,          # 稍后由调用方按 equity 计算
        "length_days": ((rec_i - peak_i) if rec_i is not None
                         else (len(equity) - 1 - peak_i)),
        "_peak_i": peak_i,
        "_trough_i": trough_i,
    }


def calmar(cagr_value: float, maxdd: float) -> float:
    """卡玛比率 = 年化收益 / |最大回撤|。"""
    if maxdd >= 0:
        return 0.0
    return cagr_value / abs(maxdd)


def yearly_returns(equity: Sequence[float], dates: Sequence[str]) -> Dict[str, float]:
    """按自然年切分的收益率。

    语义
    ----
    * 序列第一年：用该年**第一个观测值**作为基准。因此第一年的收益
      不包含首日之前的那一段（没有信息就无法计算）。
    * 后续年份：用**上一年的最后一个观测值**作为基准，
      所以 ``year[Y] == equity[end of Y] / equity[end of Y-1] - 1``。
    """
    buckets: Dict[str, List[float]] = {}
    for i, d in enumerate(dates):
        buckets.setdefault(d[:4], []).append(float(equity[i]))
    out: Dict[str, float] = {}
    prev_close = None
    for y in sorted(buckets):
        vals = buckets[y]
        base = vals[0] if prev_close is None else prev_close
        out[y] = (vals[-1] / base - 1.0) if base > 0 else 0.0
        prev_close = vals[-1]
    return out


def summarize(
    equity: Sequence[float],
    dates: Sequence[str],
    rf: float = DEFAULT_RF,
) -> Dict:
    """一次性算出全部常用指标。

    这是本项目对外的主要指标出口，面板与 CLI 都以它为准。
    """
    e = _finite(equity)
    r = daily_returns(e)
    c = cagr(e)
    v = volatility(r)
    mdd, mdd_peak_idx, mdd_trough_idx = max_drawdown_peak_trough(e)
    mdd_date = (dates[mdd_trough_idx]
                if (mdd_trough_idx is not None and dates) else None)
    mdd_peak_date = (dates[mdd_peak_idx]
                     if (mdd_peak_idx is not None and dates) else None)
    dn = downside_deviation(r)
    y = yearly_returns(e, dates)
    neg_years = [k for k, v_ in y.items() if v_ < 0]
    return {
        "total": (e[-1] / e[0] - 1.0) if e and e[0] > 0 else 0.0,
        "cagr": c,
        "vol": v,
        "sharpe": sharpe(c, v, rf),
        "sortino": sortino(c, dn, rf),
        "maxdd": mdd,
        "maxdd_date": mdd_date,
        "maxdd_peak_date": mdd_peak_date,
        "calmar": calmar(c, mdd),
        "win_rate": (sum(1 for x in r if x > 0) / len(r)) if r else 0.0,
        "days": max(len(e) - 1, 0),
        "start": dates[0] if dates else None,
        "end": dates[-1] if dates else None,
        "yearly": y,
        "loss_years": neg_years,
    }
