# -*- coding: utf-8 -*-
"""自定义策略的有效性检验 / Validity checks for custom strategies.

为什么需要这个模块
------------------
引擎能跑任意策略，但"跑出数字"不等于"数字有效"。一个自定义策略在
**样本内**跑出 25% 年化，可能只是因为参数挑得刚好适合那段历史。
真正要回答的问题是：

    这个策略的有效性，扛不扛得住一段它没见过的历史？

本模块提供三种检验，按诚实度从低到高排列：

1. :func:`holdout` —— 单次样本内/样本外切分。看衰减。
2. :func:`parameter_sweep` —— 参数网格搜索 + 样本外验证。
   关键输出是 **overfit gap**：样本内最优参数到了样本外还剩多少。
   同时给出"先知"（直接用样本外最优参数）的成绩作为对照 ——
   两者差距越大，说明样本内挑选越可能只是运气。
3. :func:`walk_forward` —— 滚动前推（walk-forward）。把历史切成若干段，
   每段用之前的数据选参数、在这段上检验，把所有样本外段拼成一条净值。
   这是最接近"真实使用"的检验方式。

统一约定
--------
* **预热（warmup）**：策略函数只能看到"当前日及之前"的数据（见
  ``vlab.guard``）。因此需要回看窗口的策略（如 60 日动量）必须在
  **更早的起点**上跑，然后对净值曲线取子集。本模块的所有函数都在
  **完整历史上运行**，再按日期切分指标 —— 这样预热天然可用。
* **样本外段不重置资金**：单次切分（:func:`holdout`）是连续跑完再取
  子集，保留真实路径依赖；滚动前推（:func:`walk_forward`）让**账户**
  跨段连续 —— 每一段接着上一段真的执行完的持仓与现金往下走
  （Phase 5c）。这与"每次重新给 100 万"不同，但后者会人为抹掉策略的
  历史包袱。两种口径都列在结果里，由使用者选择。
* **起点不可用即跳过**：若某段起始日早于标的上市日，该段会被引擎
  按"未上市资产留在现金"处理，而不是穿越时空。

本模块不产生任何收益承诺，所有输出都必须连同免责声明一起呈现。
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import engine
from .core.account import AccountState
from .core.decision import StrategyDecision
from .metrics import summarize

#: 权重函数签名。**新契约**要求返回 :class:`StrategyDecision`
#: （不动 / 再平衡 / 清仓）；旧的权重字典写法仍被接受一个版本。
WeightsFn = Callable[[str, Dict, Sequence, int], Any]

DEFAULT_BT = {
    "start_cash": 1_000_000.0,
    "fee_bps": engine.DEFAULT_FEE_BPS,
    "slip_bps": engine.DEFAULT_SLIP_BPS,
}


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------
def _slice_curve(curve: List[Dict], start: Optional[str],
                  end: Optional[str]) -> List[Dict]:
    out = []
    for c in curve:
        d = c["d"]
        if start and d < start:
            continue
        if end and d > end:
            continue
        out.append(c)
    return out


def _metrics(curve: List[Dict]) -> Dict:
    if len(curve) < 2:
        return {}
    return summarize([c["eq"] for c in curve], [c["d"] for c in curve])


def _first_index_at_or_after(curve: List[Dict], d0: str) -> int:
    for i, c in enumerate(curve):
        if c["d"] >= d0:
            return i
    return len(curve)


def _run(weights_fn: WeightsFn, mat: Dict, dates: Sequence[str],
         bt: Dict) -> List[Dict]:
    res = engine.backtest(weights_fn, mat, dates, **bt)
    return res["curve"]


def _run_window(weights_fn: WeightsFn, mat: Dict, dates: Sequence[str],
                bt: Dict, initial_state: Optional[AccountState] = None,
                trade_window: Optional[Tuple[str, str]] = None) -> Dict:
    """跑一段"账户"，并把**结束时的账户状态**带回来（Phase 5c）。

    ``initial_state`` 给的是上一段留下的账户；``trade_window`` 是这一段
    的日子（闭区间）。策略仍然看到完整历史（预热不丢），但账户只在
    窗口里存在。
    """
    kw = dict(bt)
    if initial_state is not None:
        kw["initial_state"] = initial_state
    if trade_window is not None:
        kw["trade_window"] = trade_window
    return engine.backtest(weights_fn, mat, dates, **kw)


def _slice_mat(mat: Dict, start: int, end: int) -> Dict[str, List[Optional[float]]]:
    """按列区间切行情矩阵（与 ``dates`` 的切片**严格对齐**）。

    回测引擎用 ``mat[c][i]`` 按**下标**取价，所以只要 ``dates`` 被切过，
    ``mat`` 必须切同样的区间 —— 否则第 i 个交易日拿到的其实是
    全历史第 i 天的价格（"行情错位"）。

    历史上 :func:`walk_forward` 就栽在这里：它把完整 ``mat`` 配上被切过的
    ``dates`` 去跑样本外段，于是样本外段实际用的是全历史开头那几天的行情。
    """
    return {c: col[start:end] for c, col in mat.items()}


def _metric_of(curve: List[Dict], key: str) -> float:
    m = _metrics(curve)
    return float(m.get(key, 0.0) or 0.0)


# --------------------------------------------------------------------------
# 1) 单次样本内 / 样本外切分
# --------------------------------------------------------------------------
def holdout(
    weights_fn: WeightsFn,
    mat: Dict,
    dates: Sequence[str],
    split_ratio: float = 0.7,
    split_date: Optional[str] = None,
    **bt,
) -> Dict:
    """切一段历史做样本外检验。

    参数
    ----
    split_ratio
        样本内占比（0~1）。``split_date`` 存在时优先使用它。
    split_date
        样本外的第一天，格式 ``YYYY-MM-DD``。

    返回
    ----
    ``{"split_date":..., "is": {...}, "oos": {...}, "degradation": {...},
    "oos_curve": [...]}``
    """
    bt = {**DEFAULT_BT, **bt}
    # 月末调仓日必须按**完整交易日历**判断（见 engine.month_ends）。
    # 否则"这段历史切在哪里"会凭空改写已经发生的交易。
    bt.setdefault("calendar", dates)
    curve = _run(weights_fn, mat, dates, bt)
    if not curve:
        return {}

    if split_date:
        idx = _first_index_at_or_after(curve, split_date)
        cut = curve[idx]["d"] if idx < len(curve) else curve[-1]["d"]
    else:
        idx = max(1, int(len(curve) * split_ratio))
        idx = min(idx, len(curve) - 1)
        cut = curve[idx]["d"]

    is_curve = curve[:idx]
    oos_curve = curve[idx:]
    m_is = _metrics(is_curve)
    m_oos = _metrics(oos_curve)

    deg = {}
    for k in ("cagr", "sharpe", "maxdd", "calmar"):
        if k in m_is and k in m_oos:
            deg[k] = m_oos[k] - m_is[k]

    return {
        "split_date": cut,
        "is": m_is,
        "oos": m_oos,
        "degradation": deg,
        "is_curve": is_curve,
        "oos_curve": oos_curve,
        "n_is": len(is_curve),
        "n_oos": len(oos_curve),
    }


# --------------------------------------------------------------------------
# 2) 参数网格搜索 + 样本外验证
# --------------------------------------------------------------------------
def parameter_sweep(
    make_fn: Callable[[dict], WeightsFn],
    grid: Sequence[Dict],
    mat: Dict,
    dates: Sequence[str],
    split_ratio: float = 0.7,
    split_date: Optional[str] = None,
    metric: str = "sharpe",
    **bt,
) -> Dict:
    """参数网格搜索，样本内选优后在样本外检验。

    参数
    ----
    make_fn
        由**参数字典**构造权重函数的工厂：``make_fn({"lookback": 60})``。
        如果你的工厂是按关键字定义的，用 lambda 包一层：
        ``lambda p: make_mom(**p)``。
    grid
        参数字典列表。每个字典是一组参数。
    metric
        样本内选优所用的指标，默认 ``sharpe``。

    返回
    ----
    关键字段：

    ``selected``
        样本内最优的那组参数。
    ``selected_oos``
        这组参数在样本外的成绩。
    ``oracle_oos``
        **先知基线** —— 直接用样本外最优参数时的成绩。它是搜索偏差
        的上界：如果 ``oracle_oos`` 明显高于 ``selected_oos``，
        说明"样本内挑出来的最好"其实只是运气好。
    ``overfit_gap``
        ``oracle_oos[metric] - selected_oos[metric]`` —— **非负**的搜索偏差：
        先知基线比"样本内挑出来的最优"高出多少。越大越可疑。

        .. note::
           早先的版本返回 ``selected_oos - oracle_oos``，那个值恒 ≤ 0，
           与"越大越可疑"的说法自相矛盾。现在返回正的差距值。
    ``oos_winners``
        网格里有多少组在样本外指标为正 —— 网格整体是否稳健。
    """
    bt = {**DEFAULT_BT, **bt}
    bt.setdefault("calendar", dates)
    curve_cache: Dict[str, List[Dict]] = {}

    rows = []
    for params in grid:
        key = repr(sorted(params.items()))
        fn = make_fn(params)
        curve = _run(fn, mat, dates, bt)
        curve_cache[key] = curve

        if split_date:
            idx = _first_index_at_or_after(curve, split_date)
        else:
            idx = max(1, min(int(len(curve) * split_ratio), len(curve) - 1))
        is_curve = curve[:idx]
        oos_curve = curve[idx:]
        m_is = _metrics(is_curve)
        m_oos = _metrics(oos_curve)
        rows.append({
            "params": dict(params),
            "is": m_is,
            "oos": m_oos,
            "is_metric": m_is.get(metric, 0.0),
            "oos_metric": m_oos.get(metric, 0.0),
            "key": key,
        })

    if not rows:
        return {}

    # 样本内最优
    best = max(rows, key=lambda r: r["is_metric"])
    # 先知：直接用样本外最优参数
    oracle = max(rows, key=lambda r: r["oos_metric"])

    winners = sum(1 for r in rows if r["oos_metric"] > 0)

    return {
        "metric": metric,
        "n_combos": len(rows),
        "rows": rows,
        "selected": best["params"],
        "selected_is": best["is"],
        "selected_oos": best["oos"],
        "selected_is_metric": best["is_metric"],
        "selected_oos_metric": best["oos_metric"],
        "oracle_params": oracle["params"],
        "oracle_oos": oracle["oos"],
        "oracle_oos_metric": oracle["oos_metric"],
        "overfit_gap": oracle["oos_metric"] - best["oos_metric"],
        "oos_winners": winners,
        "oos_positive_ratio": winners / len(rows),
        "split_date": best["is"].get("end") if best["is"] else None,
        "curve_of": lambda params: curve_cache[repr(sorted(params.items()))],
    }


# --------------------------------------------------------------------------
# 3) 滚动前推（walk-forward）
# --------------------------------------------------------------------------
def walk_forward(
    make_fn: Callable[[dict], WeightsFn],
    grid: Sequence[Dict],
    mat: Dict,
    dates: Sequence[str],
    n_folds: int = 4,
    metric: str = "sharpe",
    **bt,
) -> Dict:
    """滚动前推检验：每段用历史选参数，在**没见过的**下一段上检验。

    做法
    ----
    把完整历史切成 ``n_folds + 1`` 段。第 ``k`` 段的样本内 = 第 0..k-1 段，
    样本外 = 第 k 段。每段用样本内挑参数、在该段上检验，然后把所有
    样本外段**拼成一条净值**。

    这条净值是**一个账户**的净值路径（Phase 5c）：第一段用现金开户，
    之后每段接着上一段真的执行完留下的持仓与现金往下走。

    这条拼接出来的净值就是"一个从头到尾只用过当时可得信息"的策略
    的真实业绩 —— 最接近实盘的可得口径。

    诚实说明
    --------
    * **账户是连续的（Phase 5c）**：第一段用"1,000,000 现金 + 空仓"开
      户，之后每一段都接着上一段**真的执行完**留下的持仓与现金往下走。
      早先的版本是"每段用该参数把完整历史重跑一遍再切段"，于是每段的
      起始仓位来自"该参数在全部历史里的模拟"，而不是上一段的实际结果。
    * **边界日收益不再丢失**：每段的第一天不再拿自己的净值当归一化基准，
      而是从上一段结束时的账户接着算，所以切换那天的涨跌**算在里面**。
    * **样本内段不是实盘**：账户只在样本外段存在 —— 样本内是研究，
      用来看参数该不该选它，不是一个真的在交易的账户。
    * **拼接按复利链做**：各段的净值是**同一个账户**的净值路径，首尾
      相接即是全程。早先的版本把每段各自归一为 1.0 再首尾相接，那会在
      段与段之间凭空造出几次跳变 —— 切换那天的涨跌就这么被丢掉了，累计
      下来是一笔**根本不存在**的盈亏（方向取决于切换那天是涨是跌）。
    """
    bt = {**DEFAULT_BT, **bt}
    # 日历用**完整**交易日轴：样本内段是截断过的，用它自己判月末会
    # 在训练窗口末端凭空造出一次调仓（那正是"训练窗口切在哪里，
    # 样本内结果就不一样"的来源）。
    bt.setdefault("calendar", dates)
    n = len(dates)
    if n < n_folds * 2 or not grid:
        return {}

    # 把历史切成 n_folds + 1 段：第 0 段只作样本内种子，
    # 后面 n_folds 段各自是一个"样本外段"。这样正好得到 n_folds 次前推检验。
    n_seg = n_folds + 1
    fold_size = n // n_seg
    if fold_size < 2:
        return {}
    folds: List[Dict] = []
    composite: List[Dict] = []
    # 账户：只存在于样本外段之间，一路接着往下传（Phase 5c）。
    state: Optional[AccountState] = None
    start_cash = float(bt.get("start_cash", DEFAULT_BT["start_cash"]))

    for k in range(1, n_folds + 1):
        is_end = fold_size * k
        oos_start = is_end
        # 最后一段一直延到历史末尾，不留"切剩下的那几天"
        oos_end = n if k == n_folds else min(fold_size * (k + 1), n)
        if oos_start >= n or oos_end - oos_start < 2:
            continue

        # 样本内：dates 与 mat 必须切同样的区间（否则行情错位）
        is_dates = dates[:is_end]
        is_mat = _slice_mat(mat, 0, is_end)

        best = None
        for params in grid:
            fn = make_fn(params)
            curve = _run(fn, is_mat, is_dates, bt)
            m = _metrics(curve)
            v = m.get(metric, 0.0)
            if best is None or v > best[0]:
                best = (v, params)

        if best is None:
            continue
        chosen = best[1]
        fn = make_fn(chosen)
        # 样本外：这一段是一个**账户**，不是一段切出来的曲线。
        #   * 起点：上一段留下的持仓（份额）与现金；第一段则是 1,000,000
        #     现金 + 空仓（刚刚开户）。
        #   * 策略仍然看到完整历史 —— 需要回看窗口的策略不会因为窗口
        #     被截断而失去预热（这正是早先版本"跑完整历史再切段"想
        #     解决的问题，现在用 trade_window 解决）。
        res = _run_window(fn, mat, dates, bt, initial_state=state,
                          trade_window=(dates[oos_start], dates[oos_end - 1]))
        oos_curve = res["curve"]
        state = res["final_state"]
        m_oos = _metrics(oos_curve)

        folds.append({
            "fold": k,
            "is_start": dates[0],
            "is_end": dates[is_end - 1],
            "oos_start": dates[oos_start],
            "oos_end": dates[oos_end - 1],
            "chosen_params": dict(chosen),
            "is_metric": best[0],
            "oos": m_oos,
            "oos_metric": m_oos.get(metric, 0.0),
            # 段末账户：现金与持仓（份额）。它就是下一段的起点。
            "end_cash": state.cash,
            "end_positions": dict(state.positions),
        })

        # 拼接：各段的净值是**同一个账户**的净值路径（绝对值），
        # 首尾相接即是全程。边界那一天的涨跌在两段之间自然衔接，
        # 不会被"每段各自归一"抹掉。
        composite.extend(oos_curve)

    if not folds:
        return {}

    # 归一：以起始资金为 1.0（起点约等于 1，不再是"每段都从 1.0 重新开始"）。
    composite = [{"d": c["d"], "eq": c["eq"] / start_cash} for c in composite]
    wf_metrics = _metrics(composite)
    return {
        "metric": metric,
        "n_folds": len(folds),
        "folds": folds,
        "walkforward_curve": composite,
        "walkforward_metrics": wf_metrics,
        "oos_winners": sum(1 for f in folds if f["oos_metric"] > 0),
        "params_chosen": [f["chosen_params"] for f in folds],
        "start_cash": start_cash,
        "end_state": state.to_dict() if state is not None else None,
    }


# --------------------------------------------------------------------------
# 4) 一站式：拿到完整有效性报告
# --------------------------------------------------------------------------
def metrics_line(label: str, m: Dict) -> str:
    """一行指标文本。

    命令行输出与 README 里贴的"实测输出"共用它 —— 同一份渲染代码，
    文档里的命令输出才可能与真跑出来的一致。
    """
    if not m:
        return "  %s: （数据不足）" % label
    return ("  %s: 年化 %.2f%%  回撤 %.2f%%  夏普 %.2f  Calmar %.2f  交易日 %d"
            % (label, m.get("cagr", 0) * 100, m.get("maxdd", 0) * 100,
               m.get("sharpe", 0), m.get("calmar", 0), m.get("days", 0)))


def format_report(rep: Dict) -> str:
    """把 :func:`evaluate` 的结果渲染成人类可读的文本。

    **为什么要有这个函数**：README 里贴的"命令输出"必须与真正跑出来
    的一模一样，否则又是一份会漂移的手抄快照。命令行走这条路径，
    构建期写进 ``report.json`` 的也是这条路径。
    """
    out = ["=== 全样本 ==="]
    out.append(metrics_line("全样本", rep.get("full") or {}))
    for k, m in (rep.get("windows") or {}).items():
        out.append(metrics_line("窗口 %s" % k, m))
    ho = rep.get("holdout") or {}
    if ho:
        out.append("")
        out.append("=== 样本外检验（切分日 %s）===" % ho.get("split_date"))
        out.append(metrics_line("样本内", ho.get("is") or {}))
        out.append(metrics_line("样本外", ho.get("oos") or {}))
        deg = ho.get("degradation") or {}
        if "cagr" in deg:
            out.append("  年化衰减：%+.2f pp    夏普衰减：%+.2f"
                       % (deg["cagr"] * 100, deg.get("sharpe", 0.0)))
    return "\n".join(out)


def evaluate(
    weights_fn: WeightsFn,
    mat: Dict,
    dates: Sequence[str],
    split_ratio: float = 0.7,
    windows: Optional[Dict[str, Tuple[str, str]]] = None,
    **bt,
) -> Dict:
    """一次性产出自定义策略的有效性报告。

    ``windows`` 是 ``{key: (start, end)}``，用于在完整历史上按窗口
    （例如本项目的 A / B 两个口径）切片统计指标。
    """
    bt = {**DEFAULT_BT, **bt}
    bt.setdefault("calendar", dates)
    curve = _run(weights_fn, mat, dates, bt)
    out: Dict = {
        "full": _metrics(curve),
        "curve": curve,
        "holdout": holdout(weights_fn, mat, dates,
                           split_ratio=split_ratio, **bt),
    }
    if windows:
        out["windows"] = {}
        for k, (s, e) in windows.items():
            out["windows"][k] = _metrics(_slice_curve(curve, s, e))
    return out
