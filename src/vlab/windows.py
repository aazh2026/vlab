# -*- coding: utf-8 -*-
"""回测窗口定义 / Backtest windows.

**为什么需要两个窗口？**
------------------------
本项目的资产池跨越两个市场，且部分标的上市较晚（红利低波 ETF 是最后一个
上市的，它决定了"投资现实口径"的起点）。

各标的**到底哪天开始有价**不要手抄 —— 脏行情会被裁掉、上市前那段可能由
同口径指数代理接上，所以"可用起点"既不是上市日也不是抓取日。
现算的那张表在 README 的「资产池 / Universe」一节，
底层是 ``vlab.report._universe_table()``，数据来自 ``docs/report.json``。

若回测起点早于某标的的上市日，该标的的权重会被"提前入场"，
这叫**穿越时空**，会让回撤被严重低估 —— 本项目早期版本正是因此
错误地报出"2015–2026 年最大回撤仅 -13%"。

因此定义两个窗口：

``A`` 投资现实口径（2019-01-18 ~ 至今）
    起点 = **所有可投标的均已上市**的最早交易日。这是现实中能真实
    执行的口径，也是对外结论的主口径。

``B`` 长口径（含同口径指数代理）（2008-07-01 ~ 至今）
    起点 = 中证红利指数上市日（2008-07-31 附近）。对上市较晚的 ETF，
    用**同一指数**的同口径历史代理补齐上市前那段（逐个检验相对漂移
    与接缝连续性，见 ``vlab.proxy``）；没有可用代理的标的（红利低波、
    国债、货币）其权重在这段早期留在现金里。用于回答
    "这套配置在极端行情里到底扛不扛得住"。

两个窗口的结论**必须分开陈述**，混用即为误导。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

#: 窗口 key -> (起始日, 结束日, 显示名, 说明)
#:
#: **结束日写成空串 = 到最新可得交易日为止。**
#:
#: 写死一个结束日有两个坏处，而且都会静默发生：
#:
#: 1. 数据抓到新的一天，窗口却还停在旧日期上 —— 最后那个交易日被
#:    **悄悄丢掉**，回测少算一段，而报告里的"覆盖到哪天"还是旧的。
#: 2. 标签里的年份从此开始漂移：2027 年了，页面还写着"2019–2026"。
#:
#: 所以窗口的右端由**数据**决定，不由代码决定；标签里的"至今"也一样，
#: 不会过期。
WINDOWS: Dict[str, Tuple[str, str, str, str]] = {
    "A": (
        "2019-01-18",
        "",
        "投资现实口径 2019–至今",
        "起点为所有可投标的均已上市的最早交易日（红利低波 ETF 上市日）。"
        "这是现实中可执行的主口径。",
    ),
    "B": (
        "2008-07-01",
        "",
        "长口径 2008–至今（含同口径指数代理）",
        "对上市较晚的 ETF，用**同一指数**的同口径历史代理补齐上市前那段"
        "（逐个检验相对漂移与接缝连续性），覆盖 2008 金融危机；"
        "红利低波、国债、货币 ETF 没有可用的同口径代理，"
        "它们在 2008–2013 的权重留在现金里。"
        "用于检验极端行情下的抗跌能力，不代表可直接执行。",
    ),
}

#: 窗口的中英文案（与上面的元组分开存，避免改动 4 元组结构影响既有解包）
WINDOW_LABELS_EN: Dict[str, str] = {
    "A": "Investable 2019–to date",
    "B": "Long window 2008–to date (same-basis index proxies)",
}

WINDOW_NOTES_EN: Dict[str, str] = {
    "A": "Starts on the first day every investable instrument was already "
         "listed (the dividend low-vol ETF's listing date). This is the "
         "main window you could actually have traded.",
    "B": "ETFs that listed later are back-filled with the same index's own "
         "history (each pair's relative drift and seam continuity are "
         "tested). That covers the 2008 crash; the dividend low-vol, bond "
         "and money-market ETFs have no same-basis proxy, so their weights "
         "sit in cash from 2008 to 2013. Use it to stress-test downside "
         "behaviour — it is not directly executable.",
}


def window_label_en(key: str) -> str:
    return WINDOW_LABELS_EN.get(key) or window_label(key)


def window_note_en(key: str) -> str:
    return WINDOW_NOTES_EN.get(key) or window_note(key)


#: 面板默认展示的窗口
DEFAULT_WINDOW = "A"


def window_label(key: str) -> str:
    return WINDOWS[key][2]


def window_note(key: str) -> str:
    return WINDOWS[key][3]


def window_bounds(key: str, dates: Optional[Sequence[str]] = None
                  ) -> Tuple[str, str]:
    """窗口的起止日。

    ``dates`` 是**完整交易日轴**（未切窗口的那条）。给了它，窗口的右端
    就是**最新可得交易日** —— 数据多一天，窗口就多一天，不会静默丢掉
    最后那一天。没给时退回窗口自己写着的结束日（现在是空串 = 不设限）。
    """
    a, b, _n, _d = WINDOWS[key]
    if dates:
        last = dates[-1]
        b = max(b, last) if b else last
    return a, b


def slice_window(dates: List[str], mat: Dict, key: str):
    """把统一交易日轴切到指定窗口。

    返回 ``(dates, mat)``，``mat`` 的每一列都同步切片。
    """
    d0, d1 = window_bounds(key, dates)
    idx = [i for i, d in enumerate(dates) if d0 <= d <= d1]
    D = [dates[i] for i in idx]
    M = {c: [col[i] for i in idx] for c, col in mat.items()}
    return D, M


def earliest_listing(dates: List[str], mat: Dict, codes: List[str]) -> str:
    """求一组标的**全部可用**的最早交易日。

    语义是"最后一个上市的那个标的上市的那天"—— 也就是各标的首个有价日的
    **最大值**。取**最小值**是错的：那等于"只要有一个标的有价就算可投"，
    其余尚未上市的标的会被"提前入场"，回撤被严重低估
    （本项目早期正是因此错报"2015–2026 年最大回撤仅 -13%"）。

    某个标的**全程都没有价**时，返回空串 —— 它永远不会"全部可用"，
    宁可说不知道，也不要给一个偏乐观的日期。

    注意这里的 ``mat`` 是**哪个**矩阵，会改变结论
    ------------------------------------------------
    这个函数只认"矩阵里第一个非空值在第几天"，所以喂进来的矩阵是不是
    **接了指数代理的拼接矩阵**，结果完全不一样：

    * 喂**真实行情**矩阵 → 得到的是**上市日**（引擎真正能开始交易的那天）；
    * 喂**拼接**矩阵 → 上市晚的 ETF 的"首个有价日"变成了**代理指数**的第一天，
      那是历史重建的起点，不是上市日。

    要算"投资现实口径"的起点，用 :func:`investable_start`
    （它自己走真实行情），不要直接调本函数。
    """
    best = None
    for c in codes:
        col = mat.get(c) or []
        first = None
        for i, v in enumerate(col):
            if v is not None:
                first = dates[i]
                break
        if first is None:
            return ""          # 有标的全程没有价 —— 永远不就绪
        if best is None or first > best:
            best = first
    return best or (dates[0] if dates else "")


def raw_first_dates(codes: Optional[Sequence[str]] = None,
                    data_dir: Optional[str] = None
                    ) -> Dict[str, str]:
    """每个标的**真实**（不接代理）的首个有价日。

    返回 ``{代码: 日期}``；全程没有价的标的**不在字典里**（它永远不
    就绪，宁可说不知道，也不要给一个偏乐观的日期）。

    这个字典是 :func:`investable_start` 的原料，也是"到底有没有接代理"
    这件事**可以被看见**的地方 —— 只返回一个最大值的话，外界分不清
    它是从真实行情算的还是从拼接矩阵算的。
    """
    from . import engine                       # 延迟导入：engine 不依赖本模块

    if data_dir is None:
        data_dir = engine.default_data_dir()
    code_list = list(codes or engine.STRATEGY_CURRENT)
    if not code_list:
        return {}

    series = engine.load_series(semantics="investable", data_dir=data_dir)
    dates = engine.trading_dates(series)
    if not dates:
        return {}
    mat = engine.align(series, dates)

    out: Dict[str, str] = {}
    for c in code_list:
        col = mat.get(c) or []
        for i, v in enumerate(col):
            if v is not None:
                out[c] = dates[i]
                break
    return out


def investable_start(data_dir: Optional[str] = None,
                     codes: Optional[Sequence[str]] = None
                     ) -> Tuple[str, Optional[str]]:
    """投资现实口径的起点：所有可投标的**真实**首个有价日的最大值。

    返回 ``(日期, 决定这个日期的标的代码)``；算不出来时返回 ``("", None)``。

    为什么必须绕开代理拼接
    ----------------------
    上市较晚的 ETF 会被接上"同一口径指数"的代理历史（见 ``vlab.proxy``）。
    拼接之后它们的"首个有价日"变成了**代理指数**的第一天 —— 那是历史重建的
    起点，不是上市日。用它算可投起点，等于让"这个标的能不能投"取决于
    **事后**才做出的代理准入决定：某个代理一旦被接受，可投起点就会悄悄
    变成一个代理派生的日期，而且没人会发现。

    所以这里走 ``load_series(semantics="investable")``：**不接代理的真实行情**。
    脏前缀仍然照常裁掉（引擎从那天才真的能交易），但没有代理历史混进来。

    这条是从第二轮外部静态审查第 7 条来的（"investable 起点必须依据真实
    资产数据，而非已含代理的矩阵"）。
    """
    firsts = raw_first_dates(codes=codes, data_dir=data_dir)
    code_list = list(codes or (firsts and sorted(firsts)) or [])
    if not code_list:
        return "", None

    best_date = ""
    best_code: Optional[str] = None
    for c in code_list:
        first = firsts.get(c)
        if not first:
            # 有标的全程没有价 —— 它永远不就绪，宁可说不知道
            return "", None
        if not best_date or first > best_date:
            best_date = first
            best_code = c
    return best_date, best_code
