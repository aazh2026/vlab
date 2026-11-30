# -*- coding: utf-8 -*-
"""回测报告生成器 / Report builder.

产出一份**自包含**的 JSON，包含面板所需的全部内容：
窗口定义、策略指标、净值曲线、回撤序列、年度收益、回撤区间、
配置权重、黄金分档规则、方法论说明与免责声明。

设计要点：报告里显式携带 ``disclaimer`` 字段，
任何消费方（面板、GitHub Pages、Notion）都必须展示它。
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional, Sequence, Tuple

from . import engine, metrics as M, momentum as MOM, property as PROP, strategies as S, windows as W

DISCLAIMER_ZH = (
    "⚠️ 免责声明：本项目为量化研究与教学用途，所有结果基于历史数据回测，"
    "不预示未来收益，不构成任何投资建议、要约或推荐。"
    "历史表现不代表未来表现，投资有风险，决策需自负。"
)

DISCLAIMER_EN = (
    "⚠️ Disclaimer: For quantitative research and education only. All results "
    "are backtests on historical data. Past performance does not predict future "
    "returns, and nothing here constitutes investment advice, an offer, or a "
    "recommendation. Investing involves risk; you are solely responsible for "
    "your own decisions."
)

#: 决定 report.json 内容的源文件 —— 动了其中任何一个，
#: **已入库的** docs/report.json 就不再是这版代码算出来的结论了。
#: 指纹就是用来让 CI 发现"代码改了、站点没重建"这件事的：
#: 那时 docs/report.json 还是旧结论，而所有基于它的检查
#: （``sync_readme.py --check`` 只读已入库的 report.json）照样绿。
#:
#: 不含 ``cli.py`` / ``datasource.py`` / ``__init__.py`` ——
#: 它们只负责编排和抓数据，不改变报告内容。
FINGERPRINT_MODULES = (
    "engine.py",
    "guard.py",
    "metrics.py",
    "momentum.py",
    "property.py",
    "proxy.py",
    "report.py",
    "semantics.py",
    "strategies.py",
    "validate.py",
    "windows.py",
    # core/ 里的这两个直接决定"哪些行进了计算"：清洗砍掉多少天，
    # 以及哪些行会在入口就被拒。漏掉它们，指纹就答不出
    # "这份 report.json 是不是这版代码算出来的"。
    "core/quality.py",
    "core/validation.py",
)


def code_fingerprint() -> str:
    """给"决定 report.json 的那部分源码"算一个短指纹。

    指纹只依赖**源码内容**，不依赖数据 —— 所以它回答的是另一个问题：
    "这份 report.json 是不是这版代码算出来的？"
    """
    import hashlib

    h = hashlib.sha256()
    here = os.path.dirname(os.path.abspath(__file__))
    for name in sorted(FINGERPRINT_MODULES):
        h.update(name.encode("utf-8"))
        h.update(b"\0")
        try:
            with open(os.path.join(here, name), "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"<missing>")
        h.update(b"\0")
    return h.hexdigest()[:16]


#: 静态方法学条目。样本外检验、费率敏感性、网格搜索偏差这三条**不在这里**——
#: 它们由 `_methodology_computed()` / `_methodology_sweep()` 在构建期按当期
#: 数据算出来，否则数字会随每日数据刷新而变成假话（曾经就这样错过一次：
#: 页面写着"样本外夏普 0.50 → 0.89，未见衰减"，而同一页的沙盒
#: 面板显示"夏普变化 -0.254"）。
METHODOLOGY = [
    {
        "title_zh": "MA200 趋势风控层无效",
        "title_en": "MA200 trend overlay is ineffective",
        "detail_zh": "对 2008 年回撤无改善，保留反而增加复杂度，建议移除。",
        "detail_en": "No drawdown improvement in 2008; adds complexity without benefit.",
        "status": "fail",
    },
    {
        "title_zh": "美股为全收益近似",
        "title_en": "US equities use a total-return approximation",
        "detail_zh": "按固定年化分红率调整原始价格，非精确股息再投资。",
        "detail_en": "Prices adjusted by a fixed annual dividend yield, not exact reinvestment.",
        "status": "warn",
    },
    {
        "title_zh": "成交价取调仓日收盘价",
        "title_en": "Trades execute at rebalance-day close",
        "detail_zh": "不含日内择时能力，也未模拟开盘/收盘价差之外的冲击成本。",
        "detail_en": "No intraday timing; no market-impact model beyond fixed slippage.",
        "status": "warn",
    },
    {
        "title_zh": "黄金分档择时仅小幅改善",
        "title_en": "Gold banding adds little",
        "detail_zh": "年化仅提升约 0.6 个百分点，回撤未见实质改善。",
        "detail_en": "Adds ~0.6pp CAGR without materially reducing drawdown.",
        "status": "warn",
    },
]

BUGS_FIXED = [
    {
        "title_zh": "跨市场休市日未对齐",
        "title_en": "Cross-market holidays not aligned",
        "impact_zh": "休市日持仓被计为 0，测出 -90% 回撤与 1618% 波动。修复：forward-fill 对齐。",
        "impact_en": "Holiday gaps valued at zero produced a -90% drawdown. Fixed via forward-fill.",
    },
    {
        "title_zh": "货币 ETF 收益蒸发",
        "title_en": "Money-market yield evaporated",
        "impact_zh": f"净值恒定 100、收益以份额派发，价格序列看不到；全现金年化显示 0%。修复：按 {engine.MONEY_MARKET_APY * 100:.1f}% 年化合成。",
        "impact_en": f"Constant NAV hid the yield; cash showed 0% CAGR. Fixed by synthesizing {engine.MONEY_MARKET_APY * 100:.1f}% APY.",
    },
    {
        "title_zh": "权重过度归一化",
        "title_en": "Weights over-normalised",
        "impact_zh": "把未上市资产的权重挤到少数可交易资产上，制造出虚假的 -30% 单年跌幅。修复：超额权重留在现金。",
        "impact_en": "Unlisted assets' weight spilled onto tradable ones, faking a -30% year. Fixed by leaving excess in cash.",
    },
]

CURVE_POINTS = 520   # 净值曲线降采样目标点数


def _split_stats(eq: List[float], dates: Sequence[str], ratio: float) -> Dict:
    """在 ``ratio`` 处分切，返回样本内/外的指标与切分日。"""
    idx = max(1, min(int(len(eq) * ratio), len(eq) - 1))
    return {
        "cut": dates[idx],
        "is": M.summarize(eq[:idx], dates[:idx]),
        "oos": M.summarize(eq[idx:], dates[idx:]),
    }


def _methodology_computed(
    strat: S.Strategy,
    mat: Dict,
    dates: Sequence[str],
    base_cagr: float,
    cash0: float,
    fee_bps: float,
    slip_bps: float,
    calendar: Optional[Sequence[str]] = None,
) -> List[Dict]:
    """构建期算出来的两条方法学结论 —— 样本外稳健性、费率敏感性。

    这两条以前是写死的字符串。写死的问题不是"以后会过期"，
    而是**已经过期了却还在以 pass 的口吻陈述**：页面写着
    "样本内夏普 0.50 → 样本外 0.89，未见衰减"，而同一页的沙盒
    面板算出来是 0.93 → 0.68（-0.254）。同一份数据，两个结论。

    ``calendar`` 是**完整交易日历**（未切窗口的那条），用来判月末 ——
    否则"窗口切在哪里"会凭空改写已经发生的交易。
    """
    eq = [c["eq"] for c in engine.backtest(
        strat.fn, mat, dates, start_cash=cash0,
        fee_bps=fee_bps, slip_bps=slip_bps, calendar=calendar)["curve"]]

    # ---- 1. 样本外：换两个切分点，看结论是否翻转 ----
    lo = _split_stats(eq, dates, 0.5)
    hi = _split_stats(eq, dates, 0.7)
    d_lo = lo["oos"]["sharpe"] - lo["is"]["sharpe"]
    d_hi = hi["oos"]["sharpe"] - hi["is"]["sharpe"]
    flip = (d_lo > 0) != (d_hi > 0)

    def _leg(s: Dict, d: float) -> str:
        return f"{s['is']['sharpe']:.2f}→{s['oos']['sharpe']:.2f}（{d:+.2f}）"

    if flip:
        item = {
            "title_zh": "样本外结论取决于切分点",
            "title_en": "The holdout verdict depends on where you split",
            "detail_zh": (
                f"同一配置换两个切分点：切在 {lo['cut']} 夏普 {_leg(lo, d_lo)}，"
                f"切在 {hi['cut']} 夏普 {_leg(hi, d_hi)}。"
                "结论随切分点翻转 —— 单点样本外检验不能当作稳健性证据。"
            ),
            "detail_en": (
                f"Same config, two split points: at {lo['cut']} Sharpe "
                f"{lo['is']['sharpe']:.2f}→{lo['oos']['sharpe']:.2f} ({d_lo:+.2f}), "
                f"at {hi['cut']} {hi['is']['sharpe']:.2f}→{hi['oos']['sharpe']:.2f} "
                f"({d_hi:+.2f}). The verdict flips with the split — a single "
                "holdout is not evidence of robustness."
            ),
            "status": "warn",
        }
    else:
        both_up = d_lo > 0 and d_hi > 0
        item = {
            "title_zh": "样本外未见衰减" if both_up else "样本外出现衰减",
            "title_en": "No decay out-of-sample" if both_up
                       else "Decay out-of-sample",
            "detail_zh": (
                f"两个切分点方向一致：切在 {lo['cut']} 夏普 {_leg(lo, d_lo)}，"
                f"切在 {hi['cut']} 夏普 {_leg(hi, d_hi)}。"
            ),
            "detail_en": (
                f"Both splits agree: at {lo['cut']} Sharpe "
                f"{lo['is']['sharpe']:.2f}→{lo['oos']['sharpe']:.2f} ({d_lo:+.2f}), "
                f"at {hi['cut']} {hi['is']['sharpe']:.2f}→{hi['oos']['sharpe']:.2f} "
                f"({d_hi:+.2f})."
            ),
            "status": "pass" if both_up else "fail",
        }

    # ---- 2. 费率敏感性：费率翻倍，年化动多少 ----
    eq_fee = [c["eq"] for c in engine.backtest(
        strat.fn, mat, dates, start_cash=cash0,
        fee_bps=fee_bps * 2.0, slip_bps=slip_bps, calendar=calendar)["curve"]]
    cagr_fee = M.summarize(eq_fee, dates)["cagr"]
    delta_pp = (cagr_fee - base_cagr) * 100.0
    fee_item = {
        "title_zh": "费率敏感性可接受" if abs(delta_pp) < 0.3 else "费率敏感性偏大",
        "title_en": "Fee sensitivity is acceptable" if abs(delta_pp) < 0.3
                   else "Fee sensitivity is material",
        "detail_zh": (
            f"费率翻倍（{fee_bps:.0f}→{fee_bps * 2:.0f} bp）年化由 "
            f"{base_cagr * 100:.2f}% 变为 {cagr_fee * 100:.2f}%"
            f"（{delta_pp:+.2f} pp），"
            + ("结论不依赖低费率假设。" if abs(delta_pp) < 0.3
               else "结论对交易成本敏感，需要重新检查。")
        ),
        "detail_en": (
            f"Doubling fees ({fee_bps:.0f}→{fee_bps * 2:.0f} bp) moves CAGR from "
            f"{base_cagr * 100:.2f}% to {cagr_fee * 100:.2f}% ({delta_pp:+.2f} pp)."
        ),
        "status": "pass" if abs(delta_pp) < 0.3 else "warn",
    }
    return [item, fee_item]


def _fmt_params(params: Dict) -> str:
    """把参数字典写成 ``lookback=120`` 这样的短串（中英通用）。"""
    if not params:
        return "—"
    return ", ".join(f"{k}={v}" for k, v in sorted(params.items()))


def _sweep_roles(params: Dict, selected: Dict, oracle: Dict) -> List[str]:
    """这一行网格扮演什么角色：样本内选中的 / 先知基线 / 普通。

    先算出来（而不是让面板去比浮点数），面板只要照着渲染 ——
    "哪一行是先知"这种判断只有一个地方做，才不会两处说法不一致。
    """
    roles: List[str] = []
    if params == selected:
        roles.append("selected")
    if params == oracle:
        roles.append("oracle")
    return roles


def _sweep_summary_zh(sweep: Dict) -> str:
    return (
        f"样本内挑出来的最优参数（{_fmt_params(sweep['selected'])}）到了样本外"
        f"只剩 {sweep['selected_oos_metric']:.3f} 夏普；先知基线"
        f"（{_fmt_params(sweep['oracle_params'])}）能拿到 "
        f"{sweep['oracle_oos_metric']:.3f}。overfit gap = "
        f"{sweep['overfit_gap']:.3f} —— 样本内挑参数这件事本身，"
        f"贡献了这么多运气。"
    )


def _sweep_summary_en(sweep: Dict) -> str:
    return (
        f"The in-sample winner ({_fmt_params(sweep['selected'])}) keeps only "
        f"{sweep['selected_oos_metric']:.3f} Sharpe out of sample, while the "
        f"oracle baseline ({_fmt_params(sweep['oracle_params'])}) reaches "
        f"{sweep['oracle_oos_metric']:.3f}. overfit gap = "
        f"{sweep['overfit_gap']:.3f} — that is how much of the in-sample pick "
        f"was luck."
    )


def _holdout_zh(ev: Dict) -> str:
    h = ev.get("holdout") or {}
    is_m = h.get("is") or {}
    oos_m = h.get("oos") or {}
    deg = h.get("degradation") or {}
    if not (is_m and oos_m):
        return ""
    return (
        f"样本外起始日 {h.get('split_date') or '—'}：样本内年化 "
        f"{is_m.get('cagr', 0) * 100:.2f}%、夏普 {is_m.get('sharpe', 0):.2f}；"
        f"样本外年化 {oos_m.get('cagr', 0) * 100:.2f}%、夏普 "
        f"{oos_m.get('sharpe', 0):.2f}（年化 {deg.get('cagr', 0) * 100:+.2f} "
        f"个百分点，夏普 {deg.get('sharpe', 0):+.2f}）。"
    )


def _holdout_en(ev: Dict) -> str:
    h = ev.get("holdout") or {}
    is_m = h.get("is") or {}
    oos_m = h.get("oos") or {}
    deg = h.get("degradation") or {}
    if not (is_m and oos_m):
        return ""
    return (
        f"Out-of-sample starts {h.get('split_date') or '—'}: in-sample CAGR "
        f"{is_m.get('cagr', 0) * 100:.2f}%, Sharpe {is_m.get('sharpe', 0):.2f}; "
        f"out-of-sample CAGR {oos_m.get('cagr', 0) * 100:.2f}%, Sharpe "
        f"{oos_m.get('sharpe', 0):.2f} (CAGR {deg.get('cagr', 0) * 100:+.2f} pp, "
        f"Sharpe {deg.get('sharpe', 0):+.2f})."
    )


def _momentum_demo(mat: Dict, dates: Sequence[str],
                   cash0: float, fee_bps: float, slip_bps: float) -> Dict:
    """构建期现算：动量示例策略的参数搜索 + 有效性检验。

    为什么要在构建期算
    ------------------
    README 里那段"实测一个动量轮动策略"以前是**手抄的快照**：
    写着 0.341 / 0.518 / gap 0.177，而同一份数据真跑出来是
    0.202 / 0.397 / gap 0.195 —— 数字全错，而且 gap 的**符号**
    还与代码里的定义相反（代码返回 ``oracle_oos − selected_oos``，
    恒 ≥ 0；文档却写"差距越大越可疑"，那个值越正越不可疑）。

    手抄的快照会漂，而且漂了没人知道。所以现在：
      * 参数搜索与有效性检验在**构建期**跑一次；
      * 结果写进 ``report.json``；
      * README 从 ``report.json`` 现算渲染；
      * 文档里的命令输出与 ``vlab validate`` 的真实输出**同一份代码**渲染。

    返回的字典刻意只保留文档需要的字段 —— ``report.json`` 已经很大了，
    不该塞进整条净值曲线。
    """
    from . import validate as V

    sweep = V.parameter_sweep(
        lambda p: MOM.make_weights_fn(**p), MOM.SWEEP_GRID, mat, dates,
        metric="sharpe", start_cash=cash0,
        fee_bps=fee_bps, slip_bps=slip_bps)
    if not sweep:
        return {}

    win_bounds = {k: W.window_bounds(k, dates) for k in W.WINDOWS}
    ev = V.evaluate(MOM.weights_fn, mat, dates,
                    windows=win_bounds, start_cash=cash0,
                    fee_bps=fee_bps, slip_bps=slip_bps)

    return {
        "label": "动量轮动示例策略",
        "label_en": "Momentum rotation example",
        "grid": [dict(p) for p in MOM.SWEEP_GRID],
        "metric": sweep["metric"],
        "split_date": sweep.get("split_date"),
        "selected": sweep["selected"],
        "selected_is_metric": sweep["selected_is_metric"],
        "selected_oos_metric": sweep["selected_oos_metric"],
        "oracle_params": sweep["oracle_params"],
        "oracle_oos_metric": sweep["oracle_oos_metric"],
        "overfit_gap": sweep["overfit_gap"],
        "oos_winners": sweep["oos_winners"],
        "rows": [
            {
                "params": r["params"],
                "roles": _sweep_roles(r["params"], sweep["selected"],
                                     sweep["oracle_params"]),
                "is_metric": r["is_metric"],
                "oos_metric": r["oos_metric"],
                "is_cagr": r["is"].get("cagr"),
                "oos_cagr": r["oos"].get("cagr"),
                "oos_maxdd": r["oos"].get("maxdd"),
            }
            for r in sweep["rows"]
        ],
        "summary_zh": _sweep_summary_zh(sweep),
        "summary_en": _sweep_summary_en(sweep),
        "holdout_zh": _holdout_zh(ev),
        "holdout_en": _holdout_en(ev),
        "validate_text": V.format_report(ev),
        "validate": {
            "full": ev.get("full") or {},
            "windows": ev.get("windows") or {},
            "holdout": {
                "split_date": (ev.get("holdout") or {}).get("split_date"),
                "is": (ev.get("holdout") or {}).get("is") or {},
                "oos": (ev.get("holdout") or {}).get("oos") or {},
                "degradation": (ev.get("holdout") or {}).get("degradation") or {},
            },
        },
    }


def _methodology_sweep(demo: Dict) -> Optional[Dict]:
    """网格搜索的搜索偏差 —— 用当期实跑的 sweep 结果写。

    以前这条写死成"最优网格组合样本外衰减 -0.45，已弃用该结论"，
    那个 -0.45 在仓库里**根本复现不出来**（没有对应的网格定义，
    也没有对应的代码路径）。现在它由真实的 sweep 现算。
    """
    if not demo:
        return None
    gap = demo.get("overfit_gap")
    if gap is None:
        return None
    sel = demo.get("selected") or {}
    orc = demo.get("oracle_params") or {}

    def _p(params: Dict) -> str:
        return ",".join(f"{k}={v}" for k, v in sorted(params.items()))

    # gap 越大越可疑：0.15 是一道经验线（先知比样本内最优高出 0.15 夏普）
    bad = gap >= 0.15
    return {
        "title_zh": "网格搜索最优解存在明显搜索偏差" if bad
                    else "网格搜索搜索偏差可接受",
        "title_en": "Grid-search optimum shows a clear selection bias" if bad
                    else "Grid-search selection bias is acceptable",
        "detail_zh": (
            f"样本内最优 {_p(sel)} → 样本外夏普 "
            f"{demo.get('selected_oos_metric', 0.0):.3f}；"
            f"先知基线 {_p(orc)} → 样本外夏普 "
            f"{demo.get('oracle_oos_metric', 0.0):.3f}；"
            f"overfit gap = {gap:.3f}。"
            + ("样本内挑出来的最优在样本外明显落后，先知基线才是上界。"
               if bad else "样本内选优在样本外基本站得住。")
        ),
        "detail_en": (
            f"In-sample best {_p(sel)} → out-of-sample Sharpe "
            f"{demo.get('selected_oos_metric', 0.0):.3f}; oracle baseline "
            f"{_p(orc)} → {demo.get('oracle_oos_metric', 0.0):.3f}; "
            f"overfit gap = {gap:.3f}."
        ),
        "status": "fail" if bad else "warn",
    }


def _downsample(xs: List, n: int = CURVE_POINTS) -> List[int]:
    """等距降采样索引，保留首尾。"""
    if len(xs) <= n:
        return list(range(len(xs)))
    step = (len(xs) - 1) / (n - 1)
    idx = sorted({int(round(i * step)) for i in range(n)})
    if idx[0] != 0:
        idx[0] = 0
    if idx[-1] != len(xs) - 1:
        idx[-1] = len(xs) - 1
    return idx


def build_report(
    series: Dict[str, List[tuple]],
    cash0: float = 1_000_000.0,
    fee_bps: float = engine.DEFAULT_FEE_BPS,
    slip_bps: float = engine.DEFAULT_SLIP_BPS,
    data_dir: Optional[str] = None,
    fx_status: Optional[Dict[str, Dict]] = None,
    pit_series: Optional[Dict[str, List[tuple]]] = None,
) -> Dict:
    """构建完整报告。

    ``pit_series``
        **时点口径**下的同一批行情（``load_series(semantics="point_in_time")``）。
        给了它，报告里就多一段"事后重建 vs 时点"的对照 ——
        同一交易日历、同一窗口各跑一遍，差多少就是后见值多少。
        不给就不出这一段（合成数据测试不需要它）。
    """
    dates = engine.trading_dates(series)
    mat = engine.align(series, dates)
    if data_dir is None:
        data_dir = engine.default_data_dir()

    out: Dict = {
        "generated_at": _now(),
        # 这份报告是**哪版代码**算出来的 —— CI 靠它发现"改了代码没重建站点"。
        "code_fingerprint": code_fingerprint(),
        "cash0": cash0,
        "fee_bps": fee_bps,
        "slip_bps": slip_bps,
        "universe": [
            {"code": c, "name": n, "class": k,
             "class_zh": engine.CLASS_LABELS_ZH.get(k, k),
             "name_en": engine.ASSET_NAMES_EN.get(c, n),
             "divy": y}
            for c, n, k, y in engine.UNIVERSE
        ],
        "disclaimer_zh": DISCLAIMER_ZH,
        "disclaimer_en": DISCLAIMER_EN,
        # 由 build_report 末尾按当期数据填充（见 _methodology_computed）
        "methodology": [],
        "bugs_fixed": BUGS_FIXED,
        "allocation": _allocation_table(),
        "gold_bands": [
            {"max_price": p, "weight": w} for p, w in engine.GOLD_BANDS
        ],
        "windows": {},
    }

    # ---- 房产模块：持币 vs 持房 ----
    # 用窗口 A 的 Steve 配置净值作为"持币"侧的另一条情景，
    # 以及货币基金作为基准情景。两者都明确标注为外推，不是预测。
    try:
        prop = _property_section(series, out)
        if prop:
            out["property"] = prop
    except Exception as exc:            # 房产模块失败不得影响主报告
        out["property_error"] = str(exc)

    # ---- 动量示例策略：参数搜索 + 有效性检验（构建期现算）----
    # README 里那段"实测"和贴的命令输出都从这儿取，
    # 免得手抄的快照随每日数据刷新而变成假话。
    try:
        demo = _momentum_demo(mat, dates, cash0, fee_bps, slip_bps)
        if demo:
            out["momentum_demo"] = demo
    except Exception as exc:            # 算不出来也不能让报告缺段落
        out["momentum_demo_error"] = str(exc)

    focus = None       # (strategy, matrix, dates, equity, cagr) —— 主口径推荐配置
    # ---- 目标权重的可买性：哪些日子有仓位是真的买不满 ----
    try:
        covs: Dict = {}
        for wk in W.WINDOWS:
            D_, M__ = W.slice_window(dates, mat, wk)
            if len(D_) < 30:
                continue
            covs[wk] = _weight_coverage(M__, D_, engine.STRATEGY_CURRENT)
        if covs:
            out["coverage"] = covs
    except Exception as exc:
        out["coverage_error"] = str(exc)

    # ---- 汇率缓存的事实（点数、区间、来源、多币种对表、缺了多少天）----
    try:
        out["fx"] = _fx_facts(data_dir, fx_status)
    except Exception as exc:
        out["fx_error"] = str(exc)

    # ---- 指数代理的判定结果（采纳 / 拒绝 + 实测漂移与接缝跳变）----
    try:
        out["proxy"] = engine.proxy_facts(data_dir)
    except Exception as exc:
        out["proxy_error"] = str(exc)

    # ---- 每一行的来源（真实行情 / 模型合成 / 代理拼接）----
    try:
        out["lineage"] = _lineage_section(series, out.get("proxy") or {})
    except Exception as exc:
        out["lineage_error"] = str(exc)

    # ---- 闲置现金计息的影响：默认 0 息 vs 1.8% 各跑一遍 ----
    try:
        cashchk = _cash_check(series, cash0, fee_bps, slip_bps)
        if cashchk:
            out["cash_check"] = cashchk
    except Exception as exc:
        out["cash_check_error"] = str(exc)

    # ---- 行情数据体检：每个标的的可用起点 + 疑似复权伪影的极端跳变 ----
    try:
        out["data_quality"] = _data_quality(series)
    except Exception as exc:
        out["data_quality_error"] = str(exc)

    # ---- 缓存体检：**没抓到**的标的（结果会因此不同，必须公开）----
    # 半路断网的 `vlab fetch` 会留下一个残缺的缓存，而残缺的缓存不会让
    # 任何命令失败 —— 它只会让数字悄悄变一个版本。所以这里把缺口摆出来。
    try:
        _miss = engine.cache_diagnostics(data_dir=data_dir, series=series)
        out["missing_assets"] = _miss.get("unusable") or []
    except Exception as exc:
        out["missing_assets_error"] = str(exc)

    # ---- 资产池表：可用起点 + 备注（README 的资产池表由它现算）----
    try:
        tbl = _universe_table(series, out.get("proxy") or {},
                              out.get("data_quality") or {}, dates, mat,
                              data_dir)
        if tbl:
            out["universe_table"] = tbl
    except Exception as exc:
        out["universe_table_error"] = str(exc)

    for wk in W.WINDOWS:
        D, M_ = W.slice_window(dates, mat, wk)
        if len(D) < 30:
            continue
        strategies_out: Dict = {}
        for key, strat in S.STRATEGIES.items():
            if any(c not in M_ for c in strat.codes):
                continue
            res = engine.backtest(strat.fn, M_, D, start_cash=cash0,
                                   fee_bps=fee_bps, slip_bps=slip_bps,
                                   calendar=dates)
            eq = [c["eq"] for c in res["curve"]]
            met = M.summarize(eq, D)
            if wk == W.DEFAULT_WINDOW and key == "steve":
                focus = (strat, M_, D, met["cagr"])
            idx = _downsample(eq)
            dd = M.drawdown_series(eq)
            periods = M.drawdown_periods(eq, D, top=5)
            # depth 直接按峰值->谷底计算，比取回撤序列更精确
            dmap = {d: i for i, d in enumerate(D)}
            for pd in periods:
                pi = dmap.get(pd["peak_date"])
                ti = dmap.get(pd["trough_date"])
                if pi is not None and ti is not None and eq[pi] > 0:
                    pd["depth"] = eq[ti] / eq[pi] - 1.0
                else:
                    pd["depth"] = 0.0
            periods.sort(key=lambda x: x["depth"])
            strategies_out[key] = {
                "key": key,
                "label": strat.label,
                "label_en": strat.label_en,
                "group": strat.group,
                "note": strat.note,
                "note_en": strat.note_en,
                "metrics": {
                    "total": met["total"], "cagr": met["cagr"], "vol": met["vol"],
                    "sharpe": met["sharpe"], "sortino": met["sortino"],
                    "maxdd": met["maxdd"], "maxdd_date": met["maxdd_date"],
                    "maxdd_peak_date": met["maxdd_peak_date"],
                    "calmar": met["calmar"], "win_rate": met["win_rate"],
                    "days": met["days"], "start": met["start"], "end": met["end"],
                },
                "yearly": met["yearly"],
                "loss_years": met["loss_years"],
                "final_eq": eq[-1],
                "curve": {
                    "dates": [D[i] for i in idx],
                    "eq": [eq[i] for i in idx],
                },
                "dd": {
                    "dates": [D[i] for i in idx],
                    "v": [dd[i] for i in idx],
                },
                "dd_periods": periods,
                "trade_count": len(res["trades"]),
            }
        out["windows"][wk] = {
            "key": wk,
            "label": W.window_label(wk),
            "label_en": W.window_label_en(wk),
            "note": W.window_note(wk),
            "note_en": W.window_note_en(wk),
            "start": D[0],
            "end": D[-1],
            "days": len(D),
            "strategies": strategies_out,
        }

    # ---- 事后重建 vs 时点：同一交易日历、同一窗口各跑一遍 ----
    try:
        pit = _point_in_time_section(series, pit_series, cash0, fee_bps,
                                     slip_bps, out.get("windows") or {},
                                     out.get("proxy") or {})
        if pit:
            out["point_in_time"] = pit
    except Exception as exc:
        out["point_in_time_error"] = str(exc)

    # ---- 汇率换算的影响：换算 / 不换算各跑一遍（窗口 A 主口径）----
    try:
        fxchk = _fx_check(series, data_dir, cash0, fee_bps, slip_bps)
        on = (out["windows"].get(W.DEFAULT_WINDOW, {})
              .get("strategies", {}).get("steve", {}).get("metrics"))
        if fxchk and on:
            fxchk["on"] = {"cagr": on["cagr"], "maxdd": on["maxdd"],
                           "sharpe": on["sharpe"]}
            fxchk["note_zh"], fxchk["note_en"] = _fx_check_notes(fxchk)
            out["fx_check"] = fxchk
    except Exception as exc:
        out["fx_check_error"] = str(exc)

    # ---- 方法学：样本外稳健性、费率敏感性、网格搜索偏差按当期数据现算 ----
    if focus is not None:
        strat, M_, D, base_cagr = focus
        try:
            hold, fee = _methodology_computed(
                strat, M_, D, base_cagr, cash0, fee_bps, slip_bps,
                calendar=dates)
            rest = list(METHODOLOGY)
            gold = _methodology_gold(
                out["windows"].get(W.DEFAULT_WINDOW, {}).get("strategies", {}))
            if gold:
                for i, m in enumerate(rest):
                    if "黄金分档" in m.get("title_zh", ""):
                        rest[i] = gold
                        break
                else:
                    rest.append(gold)
            sweep_item = _methodology_sweep(out.get("momentum_demo") or {})
            items = [hold]
            if sweep_item:
                items.append(sweep_item)
            items.append(fee)
            # 「买不满」的披露：窗口早期权重滞留现金，必须写进方法学
            for wk in W.WINDOWS:
                cov_item = _methodology_coverage(
                    (out.get("coverage") or {}).get(wk) or {},
                    W.window_label(wk), W.window_label_en(wk))
                if cov_item:
                    items.append(cov_item)
            # 指数代理：采纳了哪些、拒绝了哪些、哪些是真的没有代理
            proxy_item = _methodology_proxy(out.get("proxy") or {})
            if proxy_item:
                items.append(proxy_item)
            # 汇率换算：用了哪组货币对、缺了多少天、有多陈旧
            fx_item = _methodology_fx(out.get("fx") or {})
            if fx_item:
                items.append(fx_item)
            # 行情数据体检：脏数据被清掉过没有、还有没有极端跳变
            dq_item = _methodology_data_quality(out.get("data_quality") or {})
            if dq_item:
                items.append(dq_item)
            # 长窗口到底是哪种口径：事后重建 vs 时点，各跑一遍差多少
            pit_item = _methodology_point_in_time(
                out.get("point_in_time") or {}, out.get("lineage") or {})
            if pit_item:
                items.append(pit_item)
            out["methodology"] = items + rest
        except Exception as exc:        # 算不出来也不能让报告缺段落
            out["methodology"] = list(METHODOLOGY)
            out["methodology_error"] = str(exc)
    else:
        out["methodology"] = list(METHODOLOGY)
    return out


def _data_quality(series: Dict[str, List[tuple]]) -> Dict:
    """行情数据体检：每个标的的可用起点 + 疑似复权伪影的极端跳变。

    - 起点：前复权序列在极端分红/拆分历史上会算出负价，入口处会把那段丢掉，
      所以**可用起点**可能晚于上市日 —— 这一条必须公开。
    - 极端跳变：单日涨跌超过 ±50% 的地方，多数是复权/拆分伪影而不是行情。
      找出来是为了**披露**，不是为了自动修掉（自动修容易把真实崩盘也抹掉）。
    """
    assets: List[Dict] = []
    extremes: List[Dict] = []
    for code, rows in sorted(series.items()):
        if not rows:
            continue
        assets.append({"code": code, "first": rows[0][0], "last": rows[-1][0],
                       "n": len(rows)})
        for i in range(1, len(rows)):
            prev, cur = rows[i - 1][1], rows[i][1]
            if prev and prev > 0:
                ratio = cur / prev
                if ratio > 1.5 or ratio < 0.67:
                    extremes.append({"code": code, "date": rows[i][0],
                                    "ratio": round(ratio, 4)})
    return {"assets": assets, "extreme_moves": extremes,
            "n_assets": len(assets), "n_extreme": len(extremes)}


def _universe_table(series: Dict, proxy: Dict, dq: Dict,
                    dates: Optional[List[str]] = None,
                    mat: Optional[Dict] = None,
                    data_dir: Optional[str] = None) -> List[Dict]:
    """资产池表：每个标的的**可用起点**与备注（全部现算，不许手抄）。

    为什么必须现算
    --------------
    这张表以前是手抄的，里面的"首个交易日"其实是**早期缓存的起点**
    （2014-01-02 那一批），不是上市日，也不是引擎真正能用的起点。
    数据一刷新它就开始说谎 —— 而且是那种"看起来很合理"的谎。

    这里同时给出三件事实，缺一不可：

    * ``raw_first``   —— 原始缓存里这个标的的第一天（≈上市/开始抓取日）
    * ``usable_first``—— **引擎真正能用的**第一天（脏前缀裁掉、代理接上之后）
    * ``notes``       —— 这个标的被做过哪些手脚（接代理 / 裁脏段 / 合成 / 全收益近似）

    三个数经常不一样，把它们混为一谈就会得出"这个标的有 2001 年的数据"这种
    结论 —— 而实际上引擎只在代理/清洗之后的那段才有价。
    """
    usable = {a["code"]: a for a in (dq.get("assets") or [])}
    # 缓存体检：哪些标的**根本没抓到**。缺一个标的，它的目标权重会变成现金，
    # 数字就变了 —— 这行备注是唯一的提示，所以不能省。
    try:
        _diag = engine.cache_diagnostics(data_dir=data_dir, series=series)
        miss = {u["code"]: u for u in (_diag.get("unusable") or [])}
    except Exception:
        miss = {}
    cand = {c["code"]: c for c in (proxy.get("candidates") or [])}
    nop = {c["code"]: c for c in (proxy.get("no_proxy") or [])}
    unt = {u["code"]: u for u in (proxy.get("untrusted") or [])}
    proxy_src: Dict[str, List[str]] = {}
    proxy_rej: Dict[str, List[str]] = {}
    for c in (proxy.get("candidates") or []):
        p = c.get("proxy")
        if not p:
            continue
        if c.get("status") == "accepted":
            proxy_src.setdefault(p, []).append(c.get("code"))
        else:
            proxy_rej.setdefault(p, []).append(c.get("code"))

    # 窗口 A 的起点 = Steve 持仓里"可用起点最晚"的那个标的。
    # 这里走 windows.investable_start()（取各标的**首个有价日的最大值**），
    # 而不是自己拍一个日期 —— 少一个手抄的数字就少一个会漂移的谎。
    #
    # 为什么必须绕开代理拼接（第二轮外部审查第 7 条）
    # --------------------------------------------------
    # 这里传进来的 ``mat`` 是**接了指数代理之后**的矩阵。上市较晚的 ETF
    # 在它里面"有价"是从代理指数的第一天开始的 —— 那是历史重建的起点，
    # 不是上市日。拿它算"可投起点"，等于让"这个标的能不能投"取决于
    # **事后**才做出的代理准入决定：某个代理一旦被接受，这个日期会悄悄
    # 变成一个代理派生的日期，而且没人会发现。
    # investable_start() 自己走真实行情（semantics="investable"），所以它给的是
    # 真正的上市日。
    anchor = None
    anchor_date = ""
    try:
        anchor_date, anchor = W.investable_start(data_dir=data_dir)
    except Exception:
        anchor_date, anchor = "", None
    if not anchor_date and dates and mat:
        # 兜底：拿不到真实行情时退回矩阵口径，但那是"引擎可用起点"，
        # 不是"上市日" —— 下面的备注会写清楚，不让它冒充上市日。
        anchor_date = W.earliest_listing(dates, mat, list(engine.STRATEGY_CURRENT))
        if anchor_date:
            for c in engine.STRATEGY_CURRENT:
                if (usable.get(c) or {}).get("first") == anchor_date:
                    anchor = c
                    break

    rows: List[Dict] = []
    for code, name, cls, divy in engine.UNIVERSE:
        u = usable.get(code) or {}
        raw = engine.raw_span(data_dir, code) or {}
        # 备注**中英成对**生成：事实（数字、代号、原因）只写一遍，
        # 两种语言共用，省得以后改一边忘了另一边。
        notes: List[Tuple[str, str]] = []
        m = miss.get(code)
        if m:
            notes.append((
                "**缓存缺失**：%s —— 它的目标权重会变成现金"
                % (m.get("reason_zh") or m.get("reason") or ""),
                "**cache missing**: %s — its target weight turns into cash"
                % (m.get("reason_en") or m.get("reason") or "")))

        if code == "sh511990":
            notes.append((
                "净值恒定 100，按 %.1f%% 年化合成"
                % (engine.MONEY_MARKET_APY * 100.0),
                "NAV is pinned at 100; a %.1f%%/yr yield is synthesised"
                % (engine.MONEY_MARKET_APY * 100.0)))
        if divy > 0:
            notes.append((
                "全收益近似（%.1f%%/年）" % (divy * 100.0),
                "total-return approximation (%.1f%%/yr)" % (divy * 100.0)))

        c = cand.get(code)
        if c and c.get("status") == "accepted":
            notes.append((
                "接 %s 代理补齐上市前那段（漂移 %+.2f%%/年）"
                % (c.get("proxy"), (c.get("drift") or 0.0) * 100.0),
                "pre-listed period backfilled from %s (drift %+.2f%%/yr)"
                % (c.get("proxy"), (c.get("drift") or 0.0) * 100.0)))
        elif c:
            notes.append((
                "不接 %s 代理：%s"
                % (c.get("proxy"), c.get("reason") or "检验未通过"),
                "%s proxy rejected: %s"
                % (c.get("proxy"), c.get("reason_en") or "the check failed")))
        elif code in nop:
            notes.append((
                "无同口径代理：%s" % (nop[code].get("reason") or ""),
                "no comparable proxy: %s"
                % (nop[code].get("reason_en") or "none available")))

        if code in proxy_src:
            notes.append((
                "长窗口代理源：接 %s" % "、".join(sorted(proxy_src[code])),
                "long-window proxy source: %s" % ", ".join(sorted(proxy_src[code]))))
        if code in proxy_rej:
            notes.append((
                "候选代理源：%s（已拒绝）"
                % "、".join(sorted(proxy_rej[code])),
                "candidate proxy source: %s (rejected)"
                % ", ".join(sorted(proxy_rej[code]))))
        elif cls == "index" and code not in proxy_src:
            notes.append(("仅作基准指数", "benchmark index only"))

        u2 = unt.get(code)
        if u2 and (u2.get("trimmed_days") or 0) > 0:
            years = u2.get("unreconciled_years") or []
            yr = ("%s 年" % "、".join(years)) if years else "上市初期"
            yr_en = ("%s" % ", ".join(years)) if years else "early listing period"
            notes.append((
                "%s与跟踪指数对不上账，整段裁掉 %d 天"
                % (yr, u2.get("trimmed_days") or 0),
                "%s does not reconcile with its tracking index; %d days cut"
                % (yr_en, u2.get("trimmed_days") or 0)))

        dropped = raw.get("dropped") or 0
        if dropped > 0:
            notes.append((
                "复权伪影段整段丢弃 %d 天" % dropped,
                "%d days dropped as a price-adjustment artefact" % dropped))

        if code == anchor:
            notes.append(("决定窗口 A 起点（按真实上市日算）",
                          "sets the start of window A (by real listing date)"))

        notes_zh = [a for a, _b in notes]
        notes_en = [b for _a, b in notes]
        rows.append({
            "code": code,
            "name": name,
            "name_en": engine.ASSET_NAMES_EN.get(code, code),
            "class": cls,
            "class_zh": engine.CLASS_LABELS_ZH.get(cls, cls),
            "class_en": engine.CLASS_LABELS_EN.get(cls, cls),
            "raw_first": raw.get("first"),
            "raw_last": raw.get("last"),
            "raw_n": raw.get("n"),
            "clean_first": raw.get("clean_first"),
            "dropped": dropped,
            "usable_first": u.get("first"),
            "usable_last": u.get("last"),
            "usable_n": u.get("n"),
            "missing": bool(m),
            "notes": notes_zh,
            "note": "；".join(notes_zh),
            "notes_en": notes_en,
            "note_en": "; ".join(notes_en),
            "anchor": code == anchor,
        })
    return rows


def _methodology_data_quality(dq: Dict) -> Optional[Dict]:
    assets = dq.get("assets") or []
    ext = dq.get("extreme_moves") or []
    if not assets:
        return None
    late = [a for a in assets if a.get("first", "") >= "2013-01-01"]
    parts = ["%d 个标的，可用起点最早 %s，最晚 %s"
             % (len(assets),
                min(a["first"] for a in assets), max(a["first"] for a in assets))]
    if late:
        parts.append("其中 %d 个标的的可用起点晚于 2013（分红/拆分导致前复权序列"
                     "出现负价，或出现一天涨跌超过 65%% 的复权伪影，"
                     "那一段已被整段丢弃，不用前值填充）" % len(late))
    if ext:
        parts.append("检出 %d 处单日涨跌超过 ±50%% 的疑似复权伪影（%s）"
                     % (len(ext), "、".join(
                         "%s %s %.0f%%" % (e["code"], e["date"],
                                            (e["ratio"] - 1.0) * 100.0)
                         for e in ext[:3])))
    else:
        parts.append("全表没有任何一天涨跌超过 ±50% 的跳变 —— "
                     "疑似复权伪影的段落在入口处已经被整段丢弃")
    return {
        "title_zh": "行情数据体检：起点与极端跳变都公开",
        "title_en": "Data health check: usable start dates and extreme moves",
        "detail_zh": "。".join(parts) + "。",
        "detail_en": ("Usable start date per asset and every single-day move "
                      "beyond ±50% are listed in the report; the dirty prefix "
                      "of an adjusted series is dropped, never forward-filled."),
        "status": "warn" if ext else "pass",
    }


def _weight_coverage(mat: Dict, dates: Sequence[str],
                      weights: Dict[str, float]) -> Dict:
    """目标权重里有多少比例"当天真的有价可买"。

    尚未上市的 ETF 在窗口早期是没有价的 —— 引擎会把这些权重留在现金里，
    不做静默再分配（这是有意的：宁可少投，也不虚构一个买不到的仓位）。
    但后果必须如实披露：窗口 B 的前几年，"90% 仓位"其实只有 10% 在市场上，
    剩下的躺在现金里，回撤因此偏乐观。

    这个数字以前没人算过 —— 于是 README 里"窗口 B 用指数代替尚未上市的 ETF"
    这句话是**假的**（代码里根本没有代理逻辑）。现在它由数据现算。
    """
    total = float(sum(weights.values())) or 1.0
    cover: List[float] = []
    for i in range(len(dates)):
        w = 0.0
        for c, x in weights.items():
            col = mat.get(c)
            if col is not None and i < len(col) and col[i] is not None:
                w += x
        cover.append(w / total)
    if not cover:
        return {}
    below = [c for c in cover if c < 0.9]
    full_idx = next((i for i, c in enumerate(cover) if c >= 0.999), None)
    assets = []
    for c, x in sorted(weights.items(), key=lambda kv: -kv[1]):
        col = mat.get(c) or []
        first = None
        for i in range(min(len(dates), len(col))):
            if col[i] is not None:
                first = dates[i]
                break
        assets.append({"code": c, "weight": x / total, "first_date": first})
    return {
        "mean": sum(cover) / len(cover),
        "min": min(cover),
        "days_below_90": len(below),
        "total_days": len(cover),
        "share_below_90": len(below) / float(len(cover)),
        "first_full_date": dates[full_idx] if full_idx is not None else None,
        "assets": assets,
    }


def _methodology_coverage(cov: Dict, win_label: str,
                          win_label_en: Optional[str] = None) -> Optional[Dict]:
    """把"买不满"写进方法学，而不是藏进脚注。

    ``win_label_en`` 必须传英文窗口名：以前这里把中文窗口名塞进了
    ``detail_en``，于是"英文版"里混进了中文 —— 而 README.en.md 的
    规矩是**一个汉字都不许有**（有测试守着）。
    """
    if not cov:
        return None
    win_label_en = win_label_en or win_label
    share = cov.get("share_below_90") or 0.0
    if share <= 0.0:
        return {
            "title_zh": "%s内目标权重始终买得满" % win_label,
            "title_en": "Target weights were fully investable in %s" % win_label_en,
            "detail_zh": "%s内每个交易日所有目标权重都有价格，没有资金滞留现金。" % win_label,
            "detail_en": ("Every target weight had a price on every trading day in %s."
                          % win_label_en),
            "status": "pass",
        }
    worst = [a for a in cov.get("assets", []) if not a.get("first_date")]
    missing = "、".join("%s（%.0f%%）" % (a["code"], a["weight"] * 100.0)
                        for a in worst[:6])
    return {
        "title_zh": "窗口早期有 %.0f%% 的交易日目标权重买不满" % (share * 100.0),
        "title_en": "Target weights could not be filled on %.0f%% of days"
                    % (share * 100.0),
        "detail_zh": (
            f"{win_label}有 {cov['days_below_90']}/{cov['total_days']} 个交易日"
            f"（{share * 100:.0f}%）的目标权重没有对应价格的标的，"
            f"这些权重留在现金里、没有静默再分配。缺口最大时只有 "
            f"{cov['min'] * 100:.0f}% 的目标仓位真正在市场上，"
            f"全程可买满的日期从 {cov.get('first_full_date') or '窗口末尾'} 起。"
            + (f"窗口起点就缺价的有：{missing}。" if missing else "")
            + "因此该窗口的回撤偏乐观，不能直接当成实盘风险读。"
        ),
        "detail_en": (
            f"On {cov['days_below_90']}/{cov['total_days']} days ({share * 100:.0f}%) "
            f"in {win_label_en} some target weights had no listed price and stayed in "
            f"cash; at worst only {cov['min'] * 100:.0f}% of the target was "
            f"actually invested. Drawdown in that window is therefore optimistic."
        ),
        "status": "fail" if share >= 0.05 else "warn",
    }


def _pct(value, digits: int = 2, signed: bool = True) -> str:
    """把一个小数变成报告里的百分数字符串；缺值就写「-」，不写 0。"""
    if value is None:
        return "-"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    return "%+.*f%%" % (digits, number * 100.0) if signed else \
        "%.*f%%" % (digits, number * 100.0)


def _num(value, digits: int = 2) -> str:
    """一个小数变成报告里的普通数字；缺值就写「-」，不写 0。"""
    if value is None:
        return "-"
    try:
        return "%.*f" % (digits, float(value))
    except (TypeError, ValueError):
        return "-"


def _methodology_proxy(px: Dict) -> Optional[Dict]:
    """指数代理的判定结果写进方法学（采纳了谁、拒绝了谁、谁真的没有代理）。

    报告里把**预测**与**观测**分开写：

    * 预期接缝差 = 把相对漂移外推到代理起点算出来的（预测）
    * 实测接缝跳变 = 拼接之后接缝处真的跳了多少（观测）

    以前这两个数共用一个名字，报告里的"接缝跳变"到底指哪个说不清。
    """
    if not px:
        return None
    cand = px.get("candidates") or []
    acc = [c for c in cand if c.get("status") == "accepted"]
    rej = [c for c in cand if c.get("status") != "accepted"]
    nop = px.get("no_proxy") or []
    unt = px.get("untrusted") or []
    if not acc and not rej:
        return None
    acc_txt = "、".join(
        "%s←%s（相对漂移 %s/年，年化跟踪误差 %s，预期接缝差 %s（漂移外推），"
        "实测接缝跳变 %s）"
        % (c["code"], c["proxy"], _pct(c.get("drift")),
           _pct(c.get("tracking_error_annual"), signed=False),
           _pct(c.get("drift_extrapolation"), 1),
           _pct(c.get("measured_seam_jump"))) for c in acc)
    rej_txt = "、".join(
        "%s←%s（%s）" % (c["code"], c.get("proxy", "-"), c.get("reason", ""))
        for c in rej)
    nop_txt = "、".join("%s（%s）" % (c["code"], c.get("reason", ""))
                        for c in nop)
    # 风险侧对照：长期收益接近不等于风险特征接近（波动、回撤、极端行情
    # 都要看）。这一段只描述，不参与采纳决策。
    risk_zh = "、".join(
        "%s（收益相关性 %s，Beta %s，下行 Beta %s，最大回撤差异 %s，尾部相关性 %s）"
        % (c["code"], _num((c.get("risk_profile") or {}).get("return_correlation")),
           _num((c.get("risk_profile") or {}).get("beta")),
           _num((c.get("risk_profile") or {}).get("downside_beta")),
           _pct((c.get("risk_profile") or {}).get("max_drawdown_difference"), 1),
           _num((c.get("risk_profile") or {}).get("tail_correlation")))
        for c in acc if c.get("risk_profile"))
    risk_en = ", ".join(
        "%s (return correlation %s, beta %s, downside beta %s, max drawdown "
        "difference %s, tail correlation %s)"
        % (c["code"], _num((c.get("risk_profile") or {}).get("return_correlation")),
           _num((c.get("risk_profile") or {}).get("beta")),
           _num((c.get("risk_profile") or {}).get("downside_beta")),
           _pct((c.get("risk_profile") or {}).get("max_drawdown_difference"), 1),
           _num((c.get("risk_profile") or {}).get("tail_correlation")))
        for c in acc if c.get("risk_profile"))
    # 跨市场代理的信息时点对齐：收盘时刻不一样，"同一天"不等于"同一件事"。
    lagged = [(c.get("proxy"), c.get("proxy_info_lag") or 0) for c in acc
              if (c.get("proxy_info_lag") or 0) > 0]
    lagged_zh = "、".join("%s 的收盘比 A 股 ETF 晚 %d 个交易日"
                          % (p, lag) for p, lag in lagged)
    lagged_en = ", ".join(
        "%s closes %d trading session%s after the A-share ETF"
        % (p, lag, "" if lag == 1 else "s") for p, lag in lagged)
    zh = []
    if acc:
        zh.append("已采纳 %d 个同口径代理：%s。" % (len(acc), acc_txt))
    if risk_zh:
        zh.append("这些代理的风险侧对照（收益接近不等于风险接近）：%s。"
                  % risk_zh)
    if lagged_zh:
        zh.append("跨市场代理按**信息时点**对齐：%s —— 配对时用的是 ETF 收盘"
                  "那一刻**已经知道**的那个收盘，不是同一天那个还没发生的收盘。"
                  % lagged_zh)
    if rej:
        zh.append("已拒绝 %d 个：%s —— 相对漂移太大，接缝会造出假台阶，"
                  "宁可留成现金缺口。" % (len(rej), rej_txt))
    if nop:
        zh.append("另有 %d 个标的确实没有可用代理：%s；这些权重在窗口早期留在现金里。" % (len(nop), nop_txt))
    if unt:
        zh.append(
            "另有 %d 个 ETF 的前复权行情与它跟踪的指数对不上账，已按可信起点裁掉：%s。"
            % (len(unt), "、".join(
                "%s 从 %s 起采用（对不上账的年份：%s，裁掉 %d 个交易日）"
                % (u["code"], u.get("trusted_start"),
                   "、".join(u.get("unreconciled_years") or []) or "-",
                   u.get("trimmed_days") or 0) for u in unt))
            + "裁掉的那段不是填前值糊过去的，而是由上面的同口径代理接上。"
        )
    en = []
    if acc:
        en.append("Accepted %d same-scope proxies: %s." % (
            len(acc), ", ".join(
                "%s<-%s (drift %s/yr, tracking error %s, expected seam "
                "difference %s by drift extrapolation, measured seam jump %s)"
                % (c["code"], c["proxy"], _pct(c.get("drift")),
                   _pct(c.get("tracking_error_annual"), signed=False),
                   _pct(c.get("drift_extrapolation"), 1),
                   _pct(c.get("measured_seam_jump"))) for c in acc)))
    if risk_en:
        en.append("Risk-side view of the accepted proxies (a similar return "
                  "does not mean a similar risk profile): %s." % risk_en)
    if lagged_en:
        en.append("Cross-market proxies are compared at the information time: "
                  "%s, so each one is paired with the close that was already "
                  "knowable when the ETF closed." % lagged_en)
    if rej:
        en.append("Rejected %d: %s." % (
            len(rej), "; ".join("%s<-%s (%s)" % (c["code"], c.get("proxy", "-"),
                                                c.get("reason_en")
                                                or c.get("reason", ""))
                               for c in rej)))
    if nop:
        en.append("%d assets have no usable proxy at all (%s); their weights stay in cash in early windows." % (
            len(nop), "; ".join(c["code"] for c in nop)))
    if unt:
        en.append("%d ETF series did not reconcile with the index they track and were cut back to their trusted start: %s." % (
            len(unt), "; ".join("%s from %s (dropped %d days)" % (
                u["code"], u.get("trusted_start"), u.get("trimmed_days") or 0)
                for u in unt)))
    return {
        "title_zh": "早期历史用同口径指数代理补齐，并逐个检验接缝连续性",
        "title_en": "Early history back-filled with same-scope index proxies, seam-checked",
        "detail_zh": "".join(zh),
        "detail_en": " ".join(en),
        "status": "warn" if acc else ("fail" if rej else "pass"),
    }


def _lineage_section(series: Dict[str, List[tuple]], proxy: Dict) -> Dict:
    """每一行是从哪儿来的：真实行情 / 模型合成 / 代理拼接。

    报告里压成**段**（相邻同源合并成一段），逐行标记在两个地方都能查：
    引擎里 ``engine.asset_lineage()`` 逐行给，数据库里
    ``market_quotes.provenance`` 一行一个值。报告 JSON 不塞几十万行明细 ——
    那是站点体积问题，不是可追溯性问题。
    """
    from .core.provenance import (
        PROVENANCE_LABELS_EN,
        PROVENANCE_LABELS_ZH,
        lineage_counts,
        summarize_lineage,
    )

    lineage = engine.asset_lineage(series, proxy.get("candidates") or [])
    assets: List[Dict] = []
    totals: Dict[str, int] = {}
    for code, rows in sorted(lineage.items()):
        segs = summarize_lineage(rows)
        counts = lineage_counts(rows)
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
        assets.append({
            "code": code,
            "name": engine.NAME.get(code, code),
            "name_en": engine.ASSET_NAMES_EN.get(code, code),
            "rows": len(rows),
            "counts": counts,
            "segments": [
                {"start": s.start, "end": s.end, "provenance": s.provenance,
                 "provenance_zh": PROVENANCE_LABELS_ZH.get(s.provenance, s.provenance),
                 "provenance_en": PROVENANCE_LABELS_EN.get(s.provenance, s.provenance),
                 "rows": s.rows}
                for s in segs
            ],
        })
    return {
        "assets": assets,
        "totals": totals,
        "n_rows": sum(totals.values()),
        "n_assets": len(assets),
        "n_assets_with_proxy": len([a for a in assets
                                    if a["counts"].get("proxy")]),
    }


def _point_in_time_section(series: Dict[str, List[tuple]],
                            pit_series: Optional[Dict[str, List[tuple]]],
                            cash0: float, fee_bps: float, slip_bps: float,
                            windows_out: Dict,
                            proxy: Dict) -> Dict:
    """同一段历史、两种语义各跑一遍：差多少，就是后见值多少。

    口径要严：**同一个交易日历、同一个窗口**。交易日历取重建口径那一份，
    时点口径的序列按这个日历对齐（上市前那几格是空仓），两个数字才有
    可比性 —— 否则比的是"起点不同的两段历史"，那不是口径差异。
    """
    if not pit_series:
        return {}
    dates = engine.trading_dates(series)
    if not dates:
        return {}
    mat_pit = engine.align(pit_series, dates)
    lineage = engine.asset_lineage(series, proxy.get("candidates") or [])
    n_proxy_rows = sum(1 for rows in lineage.values() for _d, p in rows
                       if p == "proxy")
    out: Dict = {}
    for wk in W.WINDOWS:
        base = ((windows_out.get(wk) or {}).get("strategies", {})
                .get("steve", {}).get("metrics"))
        D, M_ = W.slice_window(dates, mat_pit, wk)
        if len(D) < 30 or not base:
            continue
        strat = S.STRATEGIES.get("steve")
        if strat is None or any(c not in M_ for c in strat.codes):
            continue
        res = engine.backtest(strat.fn, M_, D, start_cash=cash0,
                               fee_bps=fee_bps, slip_bps=slip_bps,
                               calendar=dates)
        eq = [c["eq"] for c in res["curve"]]
        met = M.summarize(eq, D)
        out[wk] = {
            "key": wk,
            "label": W.window_label(wk),
            "label_en": W.window_label_en(wk),
            "days": len(D),
            "reconstructed": {
                "cagr": base["cagr"], "maxdd": base["maxdd"],
                "sharpe": base["sharpe"], "total": base["total"],
                "start": base["start"], "end": base["end"],
            },
            "point_in_time": {
                "cagr": met["cagr"], "maxdd": met["maxdd"],
                "sharpe": met["sharpe"], "total": met["total"],
                "start": met["start"], "end": met["end"],
            },
            "delta": {
                "cagr": met["cagr"] - base["cagr"],
                "maxdd": met["maxdd"] - base["maxdd"],
                "sharpe": met["sharpe"] - base["sharpe"],
                "total": met["total"] - base["total"],
            },
        }
    return {
        "windows": out,
        "n_proxy_rows": n_proxy_rows,
        "semantics": {
            "reconstructed": "reconstructed",
            "point_in_time": "point_in_time",
        },
        "note_zh": (
            "长窗口里上市前那段行情由**事后校准**的指数代理接上，"
            "代理的校准与准入都用到了上市之后的数据 —— 所以长窗口是"
            "**事后重建**，不是时点回测。去掉代理以后同一策略、同一"
            "交易日历、同一窗口的数字见下表。"
        ),
        "note_en": (
            "In the long window the pre-listing history is stitched from an "
            "index proxy calibrated after the fact, so that window is a "
            "reconstruction, not a point-in-time backtest. The table below "
            "runs the same strategy over the same calendar and the same "
            "window without the proxy."
        ),
    }


def _methodology_point_in_time(pit: Dict, lineage: Dict) -> Optional[Dict]:
    """把"这份回测到底是哪种口径"写进方法学 —— 数字自己不会说。"""
    if not pit:
        return None
    wins = pit.get("windows") or {}
    # 挑**最长**的那个窗口来当"长窗口"：比写死 B 稳妥
    long_key = ""
    for wk, w in wins.items():
        if not long_key or (w.get("days") or 0) > (wins[long_key].get("days") or 0):
            long_key = wk
    win = wins.get(long_key) or {}
    rec = win.get("reconstructed") or {}
    pit_m = win.get("point_in_time") or {}
    delta = win.get("delta") or {}
    zh: List[str] = []
    en: List[str] = []
    if rec and pit_m:
        zh.append(
            "%s用两种语义各跑了一遍（同一交易日历、同一窗口）："
            "事后重建口径年化 %s、最大回撤 %s；时点口径年化 %s、最大回撤 %s；"
            "差 %s 个百分点。"
            % (win.get("label") or long_key,
               _pct(rec.get("cagr")), _pct(rec.get("maxdd"), 1),
               _pct(pit_m.get("cagr")), _pct(pit_m.get("maxdd"), 1),
               _pct(delta.get("cagr"))))
        en.append(
            "The %s was run under both semantics on the same calendar: "
            "reconstructed CAGR %s, max drawdown %s; point-in-time CAGR %s, "
            "max drawdown %s; the gap is %s."
            % (win.get("label_en") or long_key,
               _pct(rec.get("cagr")), _pct(rec.get("maxdd"), 1),
               _pct(pit_m.get("cagr")), _pct(pit_m.get("maxdd"), 1),
               _pct(delta.get("cagr"))))
    n_proxy = pit.get("n_proxy_rows") or 0
    n_rows = (lineage or {}).get("n_rows") or 0
    share = (float(n_proxy) / n_rows * 100.0) if n_rows else 0.0
    if n_proxy:
        zh.append("长窗口里有 %d 行行情是代理接上的（占全部行数的 %.1f%%）—— "
                  "行数不多，但正是它们让这段历史成了重建而不是时点。"
                  % (n_proxy, share))
        en.append("%d rows in the long window are proxy-stitched (%.1f%% of "
                  "all rows); they are few, but they are what makes that "
                  "history a reconstruction rather than point-in-time."
                  % (n_proxy, share))
    totals = (lineage or {}).get("totals") or {}
    if totals:
        zh.append("全部 %d 行行情都带来源标记：真实行情 %d 行、模型合成 %d 行、"
                  "代理拼接 %d 行。" % (n_rows,
                                       totals.get("actual", 0),
                                       totals.get("synthetic", 0),
                                       totals.get("proxy", 0)))
        en.append("Every one of the %d price rows carries a provenance tag: "
                  "%d actual, %d model-synthesised, %d proxy-stitched."
                  % (n_rows, totals.get("actual", 0),
                     totals.get("synthetic", 0), totals.get("proxy", 0)))
    if not zh:
        return None
    return {
        "title_zh": "长窗口是事后重建，不是时点回测（两种语义各跑一遍）",
        "title_en": "The long window is a reconstruction, not a point-in-time backtest",
        "detail_zh": "".join(zh),
        "detail_en": " ".join(en),
        "status": "warn" if n_proxy else "pass",
    }


def _fx_facts(data_dir: str, fx_status: Optional[Dict[str, Dict]] = None) -> Dict:
    """汇率缓存的事实（点数、区间、**来源**）+ **多币种对表**。
    来源必须一起报出去：ECB 参考汇率与 Yahoo 离岸价不是同一个东西，
    文档里"汇率来自哪里"那句话得跟**实际用的那个源**一致。

    还要报**每个外币标的换算成什么样**：用了哪条货币对、缺了多少天、
    最陈旧的一条有多旧。汇率缺失与汇率陈旧是两回事，都得说 ——
    以前缺汇率是"按原价算"，于是这件事根本没发生过，也就没人说得清。
    """
    _table, meta = engine.load_fx_table(data_dir)
    pairs = meta.get("pairs") or {}
    fx = engine.load_fx(data_dir)
    keys = sorted(fx)
    out = {
        "n_points": len(fx),
        "start": keys[0] if keys else None,
        "end": keys[-1] if keys else None,
        "source": engine.load_fx_meta(data_dir).get("source") or "unknown",
        "source_n_points": engine.load_fx_meta(data_dir).get("n_points"),
        # 多币种对表：现在有几组货币对、各自的点数与区间
        "pairs": pairs,
        "n_pairs": len(pairs),
        # 坏数据行（汇率为 0 或解析不出来）—— 与"缺汇率"分开报
        "n_skipped_rows": meta.get("skipped_rows", 0),
    }
    st = {c: s for c, s in (fx_status or {}).items()
          if not c.startswith("__")}
    if st:
        out["status"] = st
        out["n_missing_total"] = sum(int(s.get("n_missing") or 0)
                                     for s in st.values())
        out["n_stale_total"] = sum(int(s.get("n_stale") or 0)
                                   for s in st.values())
        out["missing_assets"] = sorted(c for c, s in st.items()
                                       if int(s.get("n_missing") or 0) > 0)
        out["stale_assets"] = sorted(c for c, s in st.items()
                                     if int(s.get("n_stale") or 0) > 0)
    return out


def _methodology_fx(fx: Dict) -> Optional[Dict]:
    """汇率换算这一环的交代：用了哪组货币对、缺了多少天、有多陈旧。

    这一段以前**不存在**：汇率缺失时引擎按原价算，于是"缺汇率"这件事
    在结果里不留痕迹。现在缺汇率的日子**不进来**，缺多少、缺在哪，都得写出来。
    """
    if not fx:
        return None
    pairs = fx.get("pairs") or {}
    st = fx.get("status") or {}
    if not pairs and not st:
        return None
    zh = []
    en = []
    if pairs:
        zh.append("汇率来自 %s，缓存 %s 点（%s 至 %s）。汇率表里有 %d 组货币对：%s。" % (
            fx.get("source") or "unknown", fx.get("n_points"),
            fx.get("start") or "-", fx.get("end") or "-", len(pairs),
            "、".join("%s（%s 点，%s 至 %s）" % (
                k, v.get("n_points"), v.get("start") or "-", v.get("end") or "-")
                for k, v in sorted(pairs.items()))))
        en.append("FX comes from %s with %s points cached (%s to %s); the rate "
                  "table holds %d pair(s): %s." % (
                      fx.get("source") or "unknown", fx.get("n_points"),
                      fx.get("start") or "-", fx.get("end") or "-", len(pairs),
                      "; ".join("%s (%s points, %s to %s)" % (
                          k, v.get("n_points"), v.get("start") or "-",
                          v.get("end") or "-") for k, v in sorted(pairs.items()))))
    if st:
        zh.append("外币标的按各自币种对折成人民币：%s。" % "、".join(
            "%s 用 %s（%d 个交易日折算成功，缺 %d 天）" % (
                c, s.get("pair") or "-", int(s.get("n_converted") or 0),
                int(s.get("n_missing") or 0))
            for c, s in sorted(st.items())))
        en.append("Foreign-currency assets are converted to CNY on their own "
                  "pairs: %s." % "; ".join(
                      "%s on %s (%d days converted, %d day(s) without a rate)" % (
                          c, s.get("pair") or "-", int(s.get("n_converted") or 0),
                          int(s.get("n_missing") or 0))
                      for c, s in sorted(st.items())))
        miss = fx.get("n_missing_total") or 0
        stale = fx.get("n_stale_total") or 0
        if miss:
            zh.append("拿不到汇率的那 %d 天**没有**本位币价格 —— "
                      "这些天不进净值曲线，也不按原价凑数（早期引擎是按原价算的，"
                      "那会把美元价和人民币价混进同一条曲线）。" % miss)
            en.append("The %d day(s) without a rate carry **no** CNY price: they "
                      "are left out of the equity curve instead of being filled "
                      "with the raw foreign price." % miss)
        else:
            zh.append("本次换算没有一天缺汇率。")
            en.append("No day was missing a rate in this conversion.")
        if stale:
            zh.append("另有 %d 天用的是 %d 天前的汇率（超过 %d 天就算陈旧），"
                      "换算照做但把滞后天数记了下来。" % (
                          stale, 7, 7))
            en.append("%d day(s) used a rate that is more than 7 days old; the "
                      "conversion still happens, and the lag is recorded." % stale)
    skipped = fx.get("n_skipped_rows") or 0
    if skipped:
        zh.append("另有 %d 行汇率数据是坏的（汇率为 0 或解析不出来），已跳过；"
                  "坏数据不算'缺汇率'。" % skipped)
        en.append("%d rate row(s) were unusable (a rate of zero or unparsable) "
                  "and were skipped; bad data is not the same as a missing rate."
                  % skipped)
    return {
        "title_zh": "外币资产按货币对折成人民币，缺汇率的日子不凑数",
        "title_en": "Foreign assets are converted on their own pairs; missing "
                    "rates are never filled in",
        "detail_zh": "".join(zh),
        "detail_en": " ".join(en),
        "status": "warn" if (fx.get("n_missing_total") or 0) else "pass",
    }


def _fx_check(series: Dict, data_dir: str, cash0: float,
              fee_bps: float, slip_bps: float) -> Dict:
    """汇率换算到底改变了多少 —— 同一配置换算 / 不换算各跑一遍。

    不换算时美元标的是美元价，和 A 股价格混在一个组合里，单位是不齐的；
    这里比较的是**收益率口径**上的差异（这正是读者关心的那个量级）。
    """
    raw = engine.load_series(data_dir=data_dir, use_fx=False)
    if not raw:
        return {}
    rdates = engine.trading_dates(raw)
    rmat = engine.align(raw, rdates)
    D, M_ = W.slice_window(rdates, rmat, W.DEFAULT_WINDOW)
    if len(D) < 30:
        return {}
    strat = S.STRATEGIES.get("steve")
    if strat is None:
        return {}
    res = engine.backtest(strat.fn, M_, D, start_cash=cash0,
                           fee_bps=fee_bps, slip_bps=slip_bps,
                           calendar=rdates)
    met = M.summarize([c["eq"] for c in res["curve"]], D)
    return {
        "window": W.DEFAULT_WINDOW,
        "off": {"cagr": met["cagr"], "maxdd": met["maxdd"],
                "sharpe": met["sharpe"]},
    }


def _cash_check(series: Dict, cash0: float, fee_bps: float, slip_bps: float,
                apy: float = 0.018) -> Dict:
    """闲置现金计息到底改变多少 —— 同一配置两种利率各跑一遍。

    引擎默认 ``cash_apy=0``（保守口径）。这个默认值的影响不是常数：
    仓位能买满时几乎没有闲置现金，影响接近 0；早期权重买不满时
    有一大笔钱躺在账户里，利率假设就会实实在在地改变结果。
    """
    dates = engine.trading_dates(series)
    mat = engine.align(series, dates)
    strat = S.STRATEGIES.get("steve")
    if strat is None:
        return {}
    out: Dict = {"cash_apy": apy, "windows": {}}
    for wk in W.WINDOWS:
        D, M_ = W.slice_window(dates, mat, wk)
        if len(D) < 30:
            continue
        row: Dict = {}
        for key, rate in (("off", 0.0), ("on", apy)):
            res = engine.backtest(strat.fn, M_, D, start_cash=cash0,
                                  fee_bps=fee_bps, slip_bps=slip_bps,
                                  cash_apy=rate, calendar=dates)
            met = M.summarize([c["eq"] for c in res["curve"]], D)
            row[key] = {
                "cagr": met["cagr"], "maxdd": met["maxdd"],
                "sharpe": met["sharpe"], "final_eq": res["curve"][-1]["eq"],
                "interest_earned": res["interest_earned"],
            }
        row["delta_cagr_pp"] = (row["on"]["cagr"] - row["off"]["cagr"]) * 100.0
        row["delta_eq"] = row["on"]["final_eq"] - row["off"]["final_eq"]
        out["windows"][wk] = row
    out["note_zh"], out["note_en"] = _cash_check_notes(out)
    return out


def _fx_check_notes(chk: Dict) -> Tuple[str, str]:
    """汇率换算的影响写成一句话（中英成对）。"""
    off = (chk.get("off") or {}).get("cagr")
    on = (chk.get("on") or {}).get("cagr")
    if off is None or on is None:
        return "", ""
    d = (on - off) * 100.0
    zh = (f"美元资产不换汇时年化 {off * 100:.2f}%，按汇率换算成人民币后 "
          f"{on * 100:.2f}%（{d:+.2f} 个百分点）—— 跨二十五年的汇率量级，"
          f"不能当噪音。")
    en = (f"Without converting the USD assets the CAGR is {off * 100:.2f}%; "
          f"converted at the FX rate it is {on * 100:.2f}% ({d:+.2f} pp) — "
          f"a quarter-century of FX is not noise.")
    return zh, en


def _cash_check_notes(chk: Dict) -> Tuple[str, str]:
    """现金计息的影响写成一句话（中英成对）。

    为什么要有这句话：这个检查跑了两遍回测，数字在
    ``cash_check.windows`` 里躺着，但没有人把它翻译成"值多少钱"。
    """
    apy = chk.get("cash_apy", 0.0)
    wins = chk.get("windows") or {}
    if not wins:
        return "", ""
    parts_zh: List[str] = []
    parts_en: List[str] = []
    for wk in sorted(wins):
        row = wins[wk] or {}
        off = (row.get("off") or {}).get("cagr")
        on = (row.get("on") or {}).get("cagr")
        if off is None or on is None:
            continue
        parts_zh.append(
            f"窗口 {wk}：关掉 {off * 100:.2f}% → 打开 {on * 100:.2f}%"
            f"（{(on - off) * 100:+.2f} 个百分点）")
        parts_en.append(
            f"window {wk}: {off * 100:.2f}% off → {on * 100:.2f}% on "
            f"({(on - off) * 100:+.2f} pp)")
    if not parts_zh:
        return "", ""
    zh = (f"闲置现金按 {apy * 100:.1f}% 年化计息后，"
          + "；".join(parts_zh)
          + "。引擎默认不计息（保守口径），这个差额是假设带来的，不是alpha。")
    en = (f"With idle cash accruing at {apy * 100:.1f}% per year: "
          + "; ".join(parts_en)
          + ". The engine defaults to no interest (the conservative "
            "choice), so that difference is an assumption, not alpha.")
    return zh, en


def _methodology_gold(win: Dict) -> Optional[Dict]:
    """黄金分档择时到底改善了多少 —— 用当期两条曲线直接相减。"""
    a = win.get("steve", {}).get("metrics")
    b = win.get("steve_gold", {}).get("metrics")
    if not a or not b:
        return None
    d_cagr = (b["cagr"] - a["cagr"]) * 100.0
    d_dd = (b["maxdd"] - a["maxdd"]) * 100.0
    worth = d_cagr >= 1.0 or d_dd >= 1.0
    return {
        "title_zh": "黄金分档择时有实质改善" if worth else "黄金分档择时改善有限",
        "title_en": "Gold banding helps materially" if worth
                   else "Gold banding adds little",
        "detail_zh": (
            f"开启分档择时后年化 {a['cagr'] * 100:.2f}% → {b['cagr'] * 100:.2f}%"
            f"（{d_cagr:+.2f} pp），最大回撤 {a['maxdd'] * 100:.2f}% → "
            f"{b['maxdd'] * 100:.2f}%（{d_dd:+.2f} pp）。"
            + ("" if worth else "改善幅度不足以抵消多出来的一个择时参数。")
        ),
        "detail_en": (
            f"Banding moves CAGR {a['cagr'] * 100:.2f}% → {b['cagr'] * 100:.2f}% "
            f"({d_cagr:+.2f} pp) and max drawdown {a['maxdd'] * 100:.2f}% → "
            f"{b['maxdd'] * 100:.2f}% ({d_dd:+.2f} pp)."
        ),
        "status": "pass" if worth else "warn",
    }


def _allocation_table() -> List[Dict]:
    """当前建议配置的分层说明。"""
    layers = [
        ("sh511990", "流动层", "Liquidity", "货币 ETF", "Money-market ETF", 0.15),
        ("sh511010", "锁息层", "Rate lock", "国债 ETF", "Treasury bond ETF", 0.20),
        ("sh512890", "红利层", "Dividend", "红利低波 ETF",
         "Dividend low-vol ETF", 0.25),
        ("usXLF.OQ", "红利补充", "Dividend add-on", "美股金融 ETF",
         "US financials ETF", 0.05),
        ("sh510300", "宽基层", "Broad beta", "沪深300 ETF", "CSI 300 ETF", 0.15),
        ("sh513100", "成长层", "Growth", "纳指 ETF", "Nasdaq-100 ETF", 0.05),
        ("sh518880", "对冲层", "Hedge", "黄金 ETF", "Gold ETF", 0.10),
        ("usUUP.OQ", "汇率对冲", "FX hedge", "美元指数 ETF",
         "US dollar index ETF", 0.05),
    ]
    return [
        {"code": c, "layer": layer, "layer_en": layer_en,
         "name": name, "name_en": name_en, "weight": w}
        for c, layer, layer_en, name, name_en, w in layers
    ]


def _property_section(series: Dict, report: Dict) -> Optional[Dict]:
    """构建"持币 vs 持房"区块。

    两种持币情景：

    * ``money_market`` — 货币基金 1.8% 年化（基准，容易核验）
    * ``steve`` — 本项目 Steve 配置的历史月收益率外推（**外推，不是预测**）

    房价路径由 ``price_growth`` 假设驱动，因为本项目**不接入任何房产挂牌
    或成交数据**。结论因此必须看敏感性网格是否同号。
    """
    dates = engine.trading_dates(series)
    mat = engine.align(series, dates)
    D, M_ = W.slice_window(dates, mat, W.DEFAULT_WINDOW)
    if len(D) < 200:
        return None

    start = D[0]
    horizon = PROP.DEFAULT_HORIZON_YEARS

    # 基准情景：货币基金
    base = PROP.build_property_section(
        start, horizon_years=horizon,
        cash_scenario_label="货币基金 1.8% 年化",
        cash_scenario_label_en="Money-market fund at 1.8%/yr",
        cash_scenario_note="持币侧按货币基金固定年化计息。",
        cash_scenario_note_en=(
            "The cash side accrues a fixed money-market rate."))

    # 策略情景：Steve 配置的历史月收益率外推
    steve_scn = None
    strat = S.STRATEGIES.get("steve")
    if strat is not None and all(c in M_ for c in strat.codes):
        res = engine.backtest(strat.fn, M_, D, start_cash=1_000_000.0,
                               calendar=dates)
        eq = [c["eq"] for c in res["curve"]]
        mret = PROP.monthly_returns_from_equity(eq, D)
        # 外推：把历史平均月收益率平铺到投影区间
        avg = PROP.average_monthly_return(eq, D)
        months = PROP.month_grid(start, f"{int(start[:4]) + horizon:04d}-"
                                     f"{start[5:7]}-{start[8:10]}")
        flat = [avg] * len(months)
        steve_scn = PROP.build_property_section(
            start, horizon_years=horizon,
            cash_monthly_returns=flat,
            cash_scenario_label="Steve 配置历史月收益率外推",
            cash_scenario_label_en="Steve allocation, historical monthly returns extrapolated",
            cash_scenario_note=(
                "持币侧使用本项目 Steve 配置窗口 A 的历史月收益率均值外推。"
                "**这是外推，不是预测**；历史表现不代表未来表现。"),
            cash_scenario_note_en=(
                "The cash side extrapolates the historical monthly return of "
                "this project's Steve allocation in window A. "
                "**This is an extrapolation, not a forecast**; past performance "
                "does not predict future returns."))

    out = {
        "base": base,
        "steve": steve_scn,
        "window": {"start": start, "end": base["end"],
                   "label": W.window_label(W.DEFAULT_WINDOW)},
        "disclaimer_zh": (
            "⚠️ 房产对比基于未核验的占位假设（挂牌价不等于成交价，贷款与税费需银行预审）。"
            "结果仅为框架演示，不构成投资建议，不预示未来收益。"),
        "disclaimer_en": (
            "⚠️ Property comparison uses unverified placeholder assumptions. "
            "Not investment advice; past performance does not predict future returns."),
    }
    return out


def _now() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def save(report: Dict, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, separators=(",", ":"))
    return path
