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
from typing import Dict, List, Optional, Sequence

from . import engine, metrics as M, property as PROP, strategies as S, windows as W

DISCLAIMER_ZH = (
    "⚠️ 免责声明：��项目为量化研究与教学用途，所有结果基于历史数据回测，"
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


#: 静态方法学条目。样本外检验与费率敏感性这两条**不在这里**——
#: 它们由 `_methodology_computed()` 在构建期按当期数据算出来，
#: 否则数字会随每日数据刷新而变成假话（曾经就这样错过一次：
#: 页面写着"样本外夏普 0.50 → 0.89，未见衰减"，而同一页的沙盒
#: 面板显示"夏普变化 -0.254"）。
METHODOLOGY = [
    {
        "title_zh": "网格搜索最优结果过拟合",
        "title_en": "Grid-search optimum is overfit",
        "detail_zh": "最优网格组合样本外衰减 -0.45，已弃用该结论。",
        "detail_en": "Best grid combination decayed -0.45 out-of-sample; discarded.",
        "status": "fail",
    },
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
        "impact_zh": "净值恒定 100、收益以份额派发，价格序列看不到；全现金年化显示 0%。修复：按 1.8% 年化合成。",
        "impact_en": "Constant NAV hid the yield; cash showed 0% CAGR. Fixed by synthesizing 1.8% APY.",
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
) -> List[Dict]:
    """构建期算出来的两条方法学结论 —— 样本外稳健性、费率敏感性。

    这两条以前是写死的字符串。写死的问题不是"以后会过期"，
    而是**已经过期了却还在以 pass 的口吻陈述**：页面写着
    "样本内夏普 0.50 → 样本外 0.89，未见衰减"，而同一页的沙盒
    面板算出来是 0.93 → 0.68（-0.254）。同一份数据，两个结论。
    """
    eq = [c["eq"] for c in engine.backtest(
        strat.fn, mat, dates, start_cash=cash0,
        fee_bps=fee_bps, slip_bps=slip_bps)["curve"]]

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
        fee_bps=fee_bps * 2.0, slip_bps=slip_bps)["curve"]]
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
) -> Dict:
    """构建完整报告。"""
    dates = engine.trading_dates(series)
    mat = engine.align(series, dates)

    out: Dict = {
        "generated_at": _now(),
        "cash0": cash0,
        "fee_bps": fee_bps,
        "slip_bps": slip_bps,
        "universe": [
            {"code": c, "name": n, "class": k,
             "name_en": engine.ASSET_NAMES_EN.get(c, n)}
            for c, n, k, _y in engine.UNIVERSE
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

    focus = None       # (strategy, matrix, dates, equity, cagr) —— 主口径推荐配置
    for wk in W.WINDOWS:
        D, M_ = W.slice_window(dates, mat, wk)
        if len(D) < 30:
            continue
        strategies_out: Dict = {}
        for key, strat in S.STRATEGIES.items():
            if any(c not in M_ for c in strat.codes):
                continue
            res = engine.backtest(strat.fn, M_, D, start_cash=cash0,
                                   fee_bps=fee_bps, slip_bps=slip_bps)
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

    # ---- 方法学：样本外稳健性与费率敏感性按当期数据现算 ----
    if focus is not None:
        strat, M_, D, base_cagr = focus
        try:
            hold, fee = _methodology_computed(
                strat, M_, D, base_cagr, cash0, fee_bps, slip_bps)
            rest = list(METHODOLOGY[1:])
            gold = _methodology_gold(
                out["windows"].get(W.DEFAULT_WINDOW, {}).get("strategies", {}))
            if gold:
                for i, m in enumerate(rest):
                    if "黄金分档" in m.get("title_zh", ""):
                        rest[i] = gold
                        break
                else:
                    rest.append(gold)
            out["methodology"] = [hold, METHODOLOGY[0], fee] + rest
        except Exception as exc:        # 算不出来也不能让报告缺段落
            out["methodology"] = list(METHODOLOGY)
            out["methodology_error"] = str(exc)
    else:
        out["methodology"] = list(METHODOLOGY)
    return out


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
        cash_scenario_note="持币侧按货币基金固定年化计息。")

    # 策略情景：Steve 配置的历史月收益率外推
    steve_scn = None
    strat = S.STRATEGIES.get("steve")
    if strat is not None and all(c in M_ for c in strat.codes):
        res = engine.backtest(strat.fn, M_, D, start_cash=1_000_000.0)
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
                "**这是外推，不是预测**；历史表现不代表未来表现。"))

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
