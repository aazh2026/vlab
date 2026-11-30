# -*- coding: utf-8 -*-
"""策略定义 / Strategy definitions.

每个策略都是一个 ``weights_fn(date, mat, dates, index) -> StrategyDecision``。

**决策契约**（Phase 5b）
-----------------------
策略必须说清楚这一轮要做什么，三选一：

* :meth:`StrategyDecision.hold` —— 不动
* :meth:`StrategyDecision.rebalance` —— 调到目标权重
* :meth:`StrategyDecision.liquidate` —— 清仓

过去这里返回的是裸权重字典，而引擎写的是 ``weights_fn(...) or {}`` ——
于是"还没想好"（返回 None）、"清仓"（返回 {}）、"忘了写 return"
三件事被压成同一件，"忘了"会被当成清仓，悄悄改掉回测数字。
现在每个动作有自己的名字。

命名约定
--------
* ``bench_*`` —— 买入持有基准，用于对照
* ``core_*``  —— 组合型策略
"""
from __future__ import annotations

from typing import Dict

from .core.decision import StrategyDecision
from .engine import GOLD_BANDS, STRATEGY_CURRENT, const_weights


class Strategy:
    """一个策略：显示名 + 权重函数 + 涉及的资产代码 + 分组。

    显式记录 ``codes`` 是为了避免"用源码正则猜资产"这种脆弱做法
    （const_weights 把权重藏在闭包里，正则看不到）。
    """

    __slots__ = ("label", "label_en", "fn", "codes", "group", "note", "note_en")

    def __init__(self, label, fn, codes, group="core", note="",
                 label_en="", note_en=""):
        self.label = label
        self.label_en = label_en or label
        self.fn = fn
        self.codes = list(codes)
        self.group = group
        self.note = note
        self.note_en = note_en

    def __call__(self, *a, **kw):
        return self.fn(*a, **kw)

# --------------------------------------------------------------------------
# 基准：纯单资产
# --------------------------------------------------------------------------
BENCH_12 = {
    "sh510300": 1 / 12, "sh510880": 1 / 12, "sh512890": 1 / 12,
    "sh512800": 1 / 12, "sh518880": 1 / 12, "sh511010": 1 / 12,
    "sh511990": 1 / 12, "sh513100": 1 / 12, "usSPY.OQ": 1 / 12,
    "usXLF.OQ": 1 / 12, "usQQQ.OQ": 1 / 12, "usAGG.OQ": 1 / 12,
}

BENCH_7_INDEX = {
    "ixsh000300": 1 / 7, "ixsh000922": 1 / 7, "ixsh000015": 1 / 7,
    "ixsh000905": 1 / 7, "usSPY.OQ": 1 / 7, "usAGG.OQ": 1 / 7, "usGLD.OQ": 1 / 7,
}

# --------------------------------------------------------------------------
# Steve 核心配置
# --------------------------------------------------------------------------
def steve_static(d, mat, dates, i) -> StrategyDecision:
    """静态配置：权重永不改变（仅在月度调仓日按当前权重再平衡）。"""
    return StrategyDecision.rebalance(
        dict(STRATEGY_CURRENT), reason="静态配置")


def _gold_weight(gold_price: float) -> float:
    """金价分档 → 黄金目标权重。"""
    for ceiling, w in GOLD_BANDS:
        if gold_price <= ceiling:
            return w
    return 0.0


def steve_gold_timing(d, mat, dates, i) -> StrategyDecision:
    """配置 + 黄金分档择时。

    金价越低，黄金仓位越高；超过 4000 美元清零黄金。
    其余资产权重按比例缩放以保持总权重为 1（且总权重永不超过 1）。

    注意：黄金目标权重为 0 时**不是**"清仓"—— 其余资产照常持有，
    只是黄金这一档归零。这里返回的仍然是"再平衡"，因为整张组合
    还在场；只有整张组合都要变成现金时才是"清仓"。
    """
    w = dict(STRATEGY_CURRENT)
    col = mat.get("sh518880")
    gp = None
    if col is not None and i < len(col) and col[i] is not None:
        gp = col[i]
    if gp is None:
        return StrategyDecision.rebalance(w, reason="金价缺失：按静态配置")

    target_gold = _gold_weight(gp)
    base_gold = w.get("sh518880", 0.0)
    if abs(target_gold - base_gold) < 1e-9:
        return StrategyDecision.rebalance(w, reason="金价分档未变")

    others = {c: v for c, v in w.items() if c != "sh518880"}
    others_total = sum(others.values())
    scale = (1.0 - target_gold) / others_total if others_total > 0 else 0.0
    out = {c: v * scale for c, v in others.items()}
    out["sh518880"] = target_gold
    return StrategyDecision.rebalance(out, reason="金价分档择时")


# --------------------------------------------------------------------------
# 策略注册表
# --------------------------------------------------------------------------
#: 策略注册表：key -> Strategy
#:   label / label_en  → 面板上的显示名（中英各一份，EN 模式不再露中文）
#:   note  / note_en   → 悬停说明
STRATEGIES = {
    "steve": Strategy(
        "Steve 配置（静态）", steve_static,
        list(STRATEGY_CURRENT.keys()), "core",
        "当前建议配置，权重恒定，每月再平衡",
        label_en="Steve allocation (static)",
        note_en="The current recommendation: fixed weights, rebalanced monthly",
    ),
    "steve_gold": Strategy(
        "Steve 配置 + 黄金择时", steve_gold_timing,
        list(STRATEGY_CURRENT.keys()), "core",
        "在静态配置基础上，按金价分档调整黄金权重",
        label_en="Steve allocation + gold timing",
        note_en="Same as static, but the gold weight steps with the gold price",
    ),
    "eq12": Strategy(
        "12 资产等权", const_weights(BENCH_12), list(BENCH_12.keys()), "bench",
        "", label_en="12-asset equal weight",
    ),
    "eq7": Strategy(
        "7 资产等权（指数代理）", const_weights(BENCH_7_INDEX),
        list(BENCH_7_INDEX.keys()), "bench",
        "用指数代理早期尚未上市的 ETF，用于长周期检验",
        label_en="7-asset equal weight (index proxy)",
        note_en="Index proxies stand in for ETFs that had not listed yet, "
                "so the long window can be tested",
    ),
    "dividend": Strategy(
        "纯红利低波", const_weights({"sh512890": 1.0}), ["sh512890"], "bench",
        "", label_en="Dividend low-vol only"),
    "csi300": Strategy(
        "纯沪深300 ETF", const_weights({"sh510300": 1.0}), ["sh510300"], "bench",
        "", label_en="CSI 300 ETF only"),
    "csi300_ix": Strategy(
        "纯沪深300 指数", const_weights({"ixsh000300": 1.0}), ["ixsh000300"], "bench",
        "", label_en="CSI 300 index only"),
    "dividend_ix": Strategy(
        "纯中证红利指数", const_weights({"ixsh000922": 1.0}), ["ixsh000922"], "bench",
        "", label_en="CSI Dividend index only"),
    "spy": Strategy(
        "纯标普500", const_weights({"usSPY.OQ": 1.0}), ["usSPY.OQ"], "bench",
        "", label_en="S&P 500 only"),
    "gold": Strategy(
        "纯黄金 ETF", const_weights({"sh518880": 1.0}), ["sh518880"], "bench",
        "", label_en="Gold ETF only"),
    "agg": Strategy(
        "纯美债", const_weights({"usAGG.OQ": 1.0}), ["usAGG.OQ"], "bench",
        "", label_en="US aggregate bonds only"),
    "money": Strategy(
        "纯货币 ETF", const_weights({"sh511990": 1.0}), ["sh511990"], "bench",
        "", label_en="Money-market ETF only"),
    "6040": Strategy(
        "60/40 组合",
        const_weights({"sh511010": .4, "sh510300": .3,
                       "sh512890": .2, "sh518880": .1}),
        ["sh511010", "sh510300", "sh512890", "sh518880"], "bench",
        "债券 40% / 沪深300 30% / 红利低波 20% / 黄金 10%",
        label_en="60/40 portfolio",
        note_en="Bonds 40% / CSI 300 30% / dividend low-vol 20% / gold 10%",
    ),

}

#: 面板里默认高亮/置顶的策略
PRIMARY = ("steve", "steve_gold")
