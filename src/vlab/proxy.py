# -*- coding: utf-8 -*-
"""指数代理：给上市较晚的 ETF 接上一段"同一口径"的历史。

背景
----
窗口 B（2008 起）要覆盖 2008 危机，但 Steve 配置里的 A 股 ETF 大多是
2014 / 2019 年才上市的。引擎对"当日没有价格"的标的是**不参与估值**的
（宁可少投，也不虚构一个买不到的仓位），于是早期有大半目标权重躺在现金里，
窗口 B 的回撤被系统性低估。

代理不是随便找个指数接上去就行
--------------------------------
代理序列要接在 ETF 真实历史**之前**，两段必须在接缝处连续，否则回测里会
凭空多出一段收益。所以每个候选映射都要过两道关：

1. **同一口径**：跟踪同一指数 / 同一资产的不同市场载体；股息处理一致
   （A 股 ETF 的报价是全收益口径，指数是价格口径，所以指数要按声明的
   股息率折成全收益才可比 —— 这与引擎对美股用 ``DIVY`` 做全收益近似的
   做法是同一套口径）。
2. **接缝不跳变**：在 ETF 上市后的重叠区间里，对 ``log(ETF 价 / 代理价)``
   做最小二乘拟合，斜率就是**相对漂移**（两者每年差多少个百分点），
   残差的标准差则是两条曲线的**累积差距**围绕趋势线晃多大。
   代理只补上市前的历史，所以要把漂移外推回代理起点，算出**预期接缝差**
   （这是**预测**：接上去会不会造出台阶）；
   拼接之后再量一次接缝处的**实测跳变**（这是**观测**：台阶到底多大）。
   漂移太大就**拒绝**这个映射 —— 宁可留成现金缺口，也不造假的收益台阶。

   这两个数以前共用一个名字 ``seam_jump``，于是报告里那个数到底是预测
   还是观测，谁也说不清。现在分成 ``drift_extrapolation``（预测）
   与 ``measured_seam_jump``（观测）。

   另有一条同源的纪律：**年化跟踪误差只有一个来源** —— 日收益差的标准差
   年化（``core.risk_profile``）。漂移拟合的残差是**水平差**，量纲不同，
   拿它乘 √252 年化会给出差四倍的数（31.6% 对 7.4%），
   所以它单独叫 ``residual_deviation``。

对齐：价格必须是在 ETF 收盘那一刻就知道的
----------------------------------------
跨市场代理还有一个跟数据质量无关、却一样致命的坑：**两个市场的收盘时刻
不一样**。

A 股指数与 A 股 ETF 同一时段收盘，同一天的收盘当天就知道，按同一天配对
是对的。QDII ETF 不一样：美股 D 日的收盘要到北京时间 D+1 凌晨才产生，
而 QDII ETF 在 D+1 日 15:00 收盘 —— 那一刻能拿到的最新美股收盘仍然是 D 日。

按"同一天"配对，等于拿 ETF 当天收盘去比一个**还没发生**的美股收盘，
两件事被错开了一天。相关性会被系统性抹平：纳指 QDII 实测 0.17、
黄金 QDII 0.32；对齐之后分别是 0.63 与 0.66。

解法不在指标层，而在**数据准备层**：把跨市场代理的价格**回移一个交易
会话**（日期标签不动，标签 D 装的是上一个会话的收盘）。此后"同一天"的
配对自动变成信息时点上的配对 —— 漂移拟合、接缝缩放、风险侧指标都不必
再各自处理时点问题。滞后量记在 ``PROXY_INFO_LAG`` 里。

回移按**代理自己的会话**往前挪，不是按日历天：美股休市那天整个跳过，
周一装的是上一个美股交易日（周五）的收盘。

对齐之后还暴露出一件真事：QDII ETF 的**场内溢价**在美股暴跌时会大幅
扩张，把跌幅吃掉 —— 2020-03-10/13/17 纳指代理分别 −6.8%/−9.6%/−12.0%，
ETF 却是 +4.8%/+1.3%/+2.2%。所以 QDII 的尾部相关性只有 0.07，远低于
整体 0.63。这不是算错了，这正是"收益接近不等于风险接近"该被看见的东西。

先对账，再代理
--------------
接代理之前还有一道更基础的问题：**ETF 自己的那段行情可信吗？**

红利 ETF（sh510880）的前复权序列在 2009–2014 年间是坏的：它与自己跟踪的
中证红利指数对不上账，年度收益差最大 +248pp（2014 年 ETF 显示 +287%，
指数只有 +52%）。这种数据一旦进回测，回撤和收益都是假的。

所以这里先做**年度对账**：ETF 的年度收益应该和跟踪指数的年度收益接近
（差值就是股息、费率与跟踪误差，个位数百分点）；差到几十个百分点，就判定
那一年"对不上账"，ETF 的可信起点定在最后一个对不上账的年份之后。
被裁掉的那段不填前值糊弄，而是由同口径代理接上。

实测结果由 ``facts()`` 在构建期算出来，写进 ``report.json`` 的 ``proxy`` 段
（当前数据下）：

======================================  ============  ===============  ==========  ==========
映射                                     相对漂移        预期接缝差        实测跳变      结论
                                        （预测）      （漂移外推）       （观测）
======================================  ============  ===============  ==========  ==========
sh510300 ← 沪深300指数                   -0.75%/年      -7.0%            见 facts()   采纳
sh510880 ← 中证红利指数                   +0.02%/年      +0.1%            见 facts()   采纳
sh513100 ← 纳指100                        -0.16%/年      -2.0%            见 facts()   采纳
sh518880 ← 黄金ETF（美元）                -0.00%/年      -0.0%            见 facts()   采纳
sh512890 ← 中证红利指数                   +3.38%/年      +41.8%           见 facts()   拒绝
======================================  ============  ===============  ==========  ==========

被拒绝的是红利低波（sh512890）：它跟踪的是低波红利，中证红利指数复现不了，
在窗口 B 早期有 25% 的目标权重投不出去 —— 这个缺口**如实披露**，不假装有代理。

对账把两个 ETF 的坏前缀裁掉了（sh510880 裁掉 2009–2014 共 1448 个交易日，
sh510300 裁掉 2014 共 633 个交易日），裁掉的缺口由上面的代理接上。
"""

from __future__ import annotations

import json
import math
import os
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .core import quality
from .core import risk_profile
from .core.currency import FxRate, InMemoryFxTable
from .engine import BASE_CURRENCY, _years_between, currency_of

#: 候选映射：ETF → (代理标的, 股息假设(年化), 口径说明)
CANDIDATES: Dict[str, Tuple[str, float, str]] = {
    "sh510300": ("ixsh000300", 0.030, "跟踪同一指数（沪深300）"),
    "sh510880": ("ixsh000922", 0.045, "同为红利策略"),
    "sh512890": ("ixsh000922", 0.045, "同为红利策略，但低波筛选无法用指数复现"),
    "sh513100": ("usQQQ.OQ", 0.0, "跟踪同一指数（纳指100），美元报价按汇率折人民币"),
    "sh518880": ("usGLD.OQ", 0.0, "同一资产（黄金现货），美元报价按汇率折人民币"),
}

#: 代理标的的**收盘时点**相对 ETF 的信息时滞（以代理自己的交易会话计）。
#:
#: 0 = 与 ETF 同一时段收盘（A 股指数 ← A 股 ETF）：同一天的收盘当天就知道。
#: 1 = 美股 ← QDII ETF：美股 D 日的收盘要到北京时间 D+1 凌晨才产生，
#:     而 QDII ETF 在 D+1 日 15:00 收盘 —— 那一刻能拿到的最新美股收盘
#:     仍然是 D 日。按"同一天"配对，等于拿 ETF 当天收盘去比一个**还没
#:     发生**的美股收盘，相关性会被系统性抹平（实测 0.17 对 0.65）。
#:
#: 这不是"数据脏了"，是**两个市场的收盘时刻不一样**。对齐方式见
#: :func:`_proxy_prices`（把价格回移一个会话，日期标签不动）。
PROXY_INFO_LAG: Dict[str, int] = {
    "ixsh000300": 0,
    "ixsh000922": 0,
    "usQQQ.OQ": 1,
    "usGLD.OQ": 1,
}

#: 采纳门槛：相对漂移 ≤ 2%/年，且预期接缝差（漂移外推）≤ 30%
MAX_DRIFT = 0.02
MAX_SEAM = 0.30
#: 重叠交易日下限（样本太少不拟合）
MIN_OVERLAP = 200
#: 与跟踪指数的**年度收益差**门槛：超过 25pp 的年份算"对不上账"，
#: 该 ETF 的历史从最后一个对不上账的年份之后才可信。
#:
#: 触发这个门槛的是前复权序列的**断裂**：红利 ETF 的前复权价在 2009–2014
#: 之间被调整得面目全非（年度收益差最大 +248pp），而 2015 年之后与它跟踪
#: 的中证红利指数基本对得上。这类断裂不能靠"填前值"糊过去，只能承认
#: 那段行情不可信，然后用指数代理把缺口补上。
MAX_ANNUAL_DIFF = 0.25

#: 明确没有代理的标的 —— 缺口要写进报告，而不是假装不存在
NO_PROXY: Dict[str, str] = {
    "sh511010": "国债 ETF：本地没有中债长历史指数数据",
    "sh511990": "货币 ETF：本质是现金的替代，不存在风险暴露代理",
    "sh512800": "银行 ETF：本地没有银行指数的历史数据",
}

#: 同上，英文版（面板 EN 模式要显示**同一件事**）
NO_PROXY_EN: Dict[str, str] = {
    "sh511010": "Treasury ETF: no long-history China bond index data locally",
    "sh511990": "Money-market ETF: it stands in for cash, there is no risk proxy",
    "sh512800": "Bank ETF: no bank index history data locally",
}


def _read_rows(code: str, data_dir: str) -> List[dict]:
    """读本地缓存的**原始**行情行（``[{"d": ..., "c": ...}, ...]``）。

    这里刻意**不清洗** —— 对账要用原始行才看得出坏年份（清洗过的行
    已经把坏段落裁掉了，"哪一年对不上账"这个问题就问不出来了）。
    清洗在两个地方各做一次，口径都是 :mod:`vlab.core.quality`：

    * 拟合与代理序列用**干净行**（见 :func:`_clean_rows`）；
    * 对账与可信起点用**原始行**。
    """
    key = code.replace(":", "_").replace(".", "_")
    path = os.path.join(data_dir, key + ".json")
    if not os.path.exists(path):
        return []
    try:
        with open(path) as f:
            rows = json.load(f)
    except Exception:
        return []
    return rows or []


def _clean_rows(rows: List[dict]) -> List[dict]:
    """可用的那一段行情（不可信前缀被隔离掉，但没被销毁）。

    口径与引擎读入口**逐字一致**（都转调 ``core.quality``）——
    以前代理管道自己读原始缓存，一条引擎会拒掉的坏价能从代理路径
    重新进回测；现在这条缝补上了。
    """
    return quality.usable_rows(rows)


def _price_map(rows: List[dict]) -> Dict[str, float]:
    """行 → ``{日期: 收盘价}``，只收**价格有效**的行。

    没有价格的行直接跳过 —— 它不是 0，也不是"上一天的价"。
    """
    out: Dict[str, float] = {}
    for r in rows:
        d = r.get("d")
        c = r.get("c")
        if d is None or not quality.has_valid_price(c):
            continue
        out[d] = float(c)
    return out


def _as_fx_table(fx):
    """把汇率参数统一成**汇率表**。

    以前这个参数是扁平的 ``{date: rate}``（只有 USD/CNY 一组，汇率与
    "哪一组货币对"被焊死在一起）。现在统一成
    :class:`vlab.core.currency.InMemoryFxTable`（可以放多组货币对，
    取不到就是 ``None``）。旧的扁平字典仍然收 —— 收到就当成 USD/CNY 转成表。
    """
    if fx is None:
        return None
    if hasattr(fx, "lookup"):
        return fx
    rows = []
    for d, r in sorted((fx or {}).items()):
        try:
            rate = Decimal(str(r))
            day = date.fromisoformat(str(d))
        except Exception:
            continue
        if rate <= 0:
            continue
        try:
            rows.append(FxRate(base_currency="USD", quote_currency="CNY",
                               rate_date=day, rate=rate))
        except Exception:
            continue
    return InMemoryFxTable(rows)


def _proxy_prices(code: str, data_dir: str, fx, dividend_yield: float,
                  fx_status: Optional[Dict] = None) -> List[Tuple[str, float]]:
    """代理用的价格序列：原始报价 + **信息时点对齐** + 股息全收益近似
    + 汇率换算。

    顺序很重要：股息近似作用在**美元原始报价**上，汇率换算放在最后
    （换算与复利可交换，结果一致）。

    **信息时点对齐**（跨市场代理的关键一步）
    ----------------------------------------
    代理的价格必须是在 ETF 收盘**那一刻已经知道**的那个价格。

    A 股指数与 A 股 ETF 同一时段收盘，同一天的价格当天就知道，按同一天
    配对是对的。QDII ETF 不一样：美股 D 日的收盘要到北京时间 D+1 凌晨
    才产生，而 ETF 在 D+1 日 15:00 收盘 —— 那一刻能拿到的最新美股收盘
    仍然是 D 日。

    所以对有信息时滞的代理，**把价格回移一个交易会话**（日期标签不动）：
    标签 D 的点位装的是**上一个会话**的收盘。这样"同一天"的配对自动
    变成信息时点上的配对，下游（漂移拟合、接缝缩放、风险侧指标）都不必
    再各自处理时点问题。

    回移是按**代理自己的会话**往前挪，不是按日历天：美股休市那天整个
    跳过，周一装的是上一个美股交易日（周五）的收盘。

    **代理序列也要过清洗** —— 代理会接到 ETF 真实历史前面，它要是
    自己带着一条坏价，接缝处就会凭空多出一段收益。

    **汇率换算不许静默兜底** —— 拿不到汇率的那一天没有本位币价格，
    那一段不接上去（缺了多少天记在 ``fx_status`` 里，报告要披露）。
    """
    rows = _clean_rows(_read_rows(code, data_dir))
    if not rows:
        return []
    col = [(r["d"], float(r["c"])) for r in rows]
    lag = PROXY_INFO_LAG.get(code, 0)
    if lag > 0:
        col = [(col[i][0], col[i - lag][1]) for i in range(lag, len(col))]
    if dividend_yield > 0:
        base = col[0][0]
        col = [(d, p * (1.0 + dividend_yield) ** _years_between(base, d)) for d, p in col]
    # 汇率换算：代理的外币报价 → 本位币。
    # 拿不到汇率的那一天**不进来**（以前是"按原价算"，于是美元价与
    # 人民币价被混进同一条曲线），并且被记进 fx_status 交给报告披露。
    cur, declared = currency_of(code)
    if cur != BASE_CURRENCY:
        table = _as_fx_table(fx)
        if table is None:
            return []
        conv: List[Tuple[str, float]] = []
        missing: List[str] = []
        for (d, p) in col:
            try:
                hit = table.lookup(cur, BASE_CURRENCY, date.fromisoformat(d))
            except Exception:
                hit = None
            if hit is None:
                missing.append(d)
                continue
            conv.append((d, p * float(hit.rate)))
        col = conv
        if fx_status is not None:
            fx_status.update({
                "currency": cur,
                "base_currency": BASE_CURRENCY,
                "pair": "%s/%s" % (cur, BASE_CURRENCY),
                "currency_declared": declared,
                "n_days": len(conv) + len(missing),
                "n_converted": len(conv),
                "n_missing": len(missing),
                "missing_first": missing[0] if missing else "",
                "missing_last": missing[-1] if missing else "",
            })
    return col


def _measured_seam_jump(head: List[Tuple[str, float]],
                        etf_px: Dict[str, float],
                        trusted: str) -> Optional[float]:
    """接缝处**实测**的那一步跳变（对数收益）。

    左端 = 代理序列缩放后的最后一点；右端 = ETF 真实序列在可信起点之后
    的第一点。两者相接，就是拼接之后真实存在的那一步。

    它和"漂移外推"不是一回事：

    * **漂移外推**是**预测** —— 把拟合出来的漂移外推到代理起点，
      预测 ETF 与代理的比例会差多少（回答"接上去会不会造出台阶"）。
    * **实测接缝跳变**是**观测** —— 拼接处真的跳了多少（回答"台阶到底
      有多大"）。

    以前这两件事共用一个名字 ``seam_jump``，于是报告里的"预期接缝跳变"
    到底是预测还是观测，谁也说不清。现在分成两个字段。
    """
    if not head or not etf_px:
        return None
    _left_date, left_price = head[-1]
    right_dates = [d for d in sorted(etf_px) if d >= trusted]
    if not right_dates:
        return None
    right_price = etf_px[right_dates[0]]
    if not left_price or not right_price or left_price <= 0 or right_price <= 0:
        return None
    return math.log(right_price / left_price)


def _quality_of(code: str, data_dir: str) -> Dict:
    """一段缓存行情的质量体检（报告里要能查到脏了多少）。"""
    rows = _read_rows(code, data_dir)
    if not rows:
        return {}
    _tags, report = quality.assess_rows(rows)
    return report.to_dict()


def _fit_drift(a: Dict[str, float], b: Dict[str, float],
               start: Optional[str] = None) -> Optional[Dict]:
    """对 ``log(A/B)`` 做最小二乘拟合 → 相对漂移（每年）与拟合残差幅度。

    两件事一起算，因为它们是同一份拟合的两个读数：

    * **相对漂移**（斜率）—— 两者每年差多少个百分点，用来决定这个代理
      能不能用（漂移太大会在接缝处造出假台阶）。
    * **残差幅度**（残差的标准差，对数口径）—— 两条曲线的**累积差距**
      围绕趋势线晃多大。

    **注意：这里算的不是跟踪误差。** 残差是**水平差**（累积的对数比），
    拿它的标准差乘 √252 年化没有统计含义（量纲就不对）——
    跟踪误差是**日收益差**的标准差年化，在 `core.risk_profile` 里算。
    一个名字挂两种东西的后果，是 31.6% 与 7.4% 这种差四倍的"跟踪误差"。
    """
    xs: List[float] = []
    ys: List[float] = []
    for d in sorted(set(a) & set(b)):
        if start and d < start:
            continue
        pa, pb = a[d], b[d]
        if not pa or not pb:
            continue
        xs.append(d)
        ys.append(math.log(pa / pb))
    if len(xs) < MIN_OVERLAP:
        return None
    t0 = xs[0]
    xv = [_years_between(t0, d) for d in xs]
    n = len(xv)
    mx = sum(xv) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xv)
    if sxx <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xv, ys))
    slope = sxy / sxx
    residuals = [y - (my + slope * (x - mx)) for x, y in zip(xv, ys)]
    return {
        "n": n,
        "start": xs[0],
        "end": xs[-1],
        "slope": slope,
        "drift": math.exp(slope) - 1.0,
        # 水平残差的标准差（对数口径）——**不是**跟踪误差，见 docstring。
        "residual_deviation": _stdev(residuals),
    }


def _stdev(values: List[float]) -> Optional[float]:
    """样本标准差。样本不足两个点 → ``None``（不是 0：
    "算不出来"和"没有偏差"是两回事）。
    """
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(var)


def _annual_returns(col: Dict[str, float]) -> Dict[str, float]:
    """按自然年算收益率（用每年首个与末个收盘价）。"""
    first: Dict[str, str] = {}
    last: Dict[str, str] = {}
    for d in sorted(col):
        y = d[:4]
        first.setdefault(y, d)
        last[y] = d
    return {y: col[last[y]] / col[first[y]] - 1.0 for y in first}


def _unreconciled_years(etf_col: Dict[str, float],
                        index_col: Dict[str, float]) -> List[Dict]:
    """找出 ETF 与它跟踪的指数**对不上账**的年份。

    ETF 的年度收益应该和指数的年度收益接近（差值就是股息、费率与跟踪误差，
    几个百分点量级）。差到几十个百分点，就不是跟踪误差，而是行情本身坏了。
    """
    ea = _annual_returns(etf_col)
    ia = _annual_returns(index_col)
    bad: List[Dict] = []
    for y in sorted(set(ea) & set(ia)):
        diff = ea[y] - ia[y]
        if abs(diff) > MAX_ANNUAL_DIFF:
            bad.append({"year": y, "etf_return": ea[y],
                        "index_return": ia[y], "diff": diff})
    return bad


def _trusted_start(etf_col: Dict[str, float],
                   index_col: Dict[str, float]) -> Optional[str]:
    """ETF 的可信起点：最后一个对不上账的年份之后的第一个交易日。"""
    dates = sorted(etf_col)
    if not dates:
        return None
    bad = _unreconciled_years(etf_col, index_col)
    if not bad:
        return dates[0]
    last_year = bad[-1]["year"]
    for d in dates:
        if d[:4] > last_year:
            return d
    return None


def prepare(data_dir: str, fx=None
            ) -> Tuple[Dict[str, List[Tuple[str, float]]], List[Dict]]:
    """算出可采纳的代理序列，以及每个候选的完整判定记录。

    返回 ``(px_series, info)``：

    * ``px_series`` —— ``{etf: [(date, px), ...]}``，**上市之前**的代理历史
      （已按上市日价格等比缩放，接缝连续）
    * ``info`` —— 每个候选的判定（采纳 / 拒绝 + 原因 + 漂移、跟踪误差、
      漂移外推与**实测**接缝跳变）
    """
    fx = fx or {}
    px_series: Dict[str, List[Tuple[str, float]]] = {}
    info: List[Dict] = []

    for etf in sorted(CANDIDATES):
        pcode, div_yield, note = CANDIDATES[etf]
        item: Dict = {"code": etf, "proxy": pcode, "note": note,
                      "dividend_assumption": div_yield,
                      # 这个代理的收盘比 ETF 晚几个交易会话（0 = 同时段收盘）
                      "proxy_info_lag": PROXY_INFO_LAG.get(pcode, 0)}
        etf_rows_raw = _read_rows(etf, data_dir)
        px_fx: Dict = {}
        px = _proxy_prices(pcode, data_dir, fx, div_yield, px_fx)
        if px_fx:
            item["fx_status"] = px_fx
        if not etf_rows_raw or not px:
            item["status"] = "rejected"
            item["reason"] = ("缺少汇率缓存，美元代理无法折成人民币"
                              if (pcode.startswith("us") and not fx)
                              else "本地缺少 ETF 或代理的历史数据")
            item["reason_en"] = ("no FX cache, the USD proxy cannot be converted "
                                 "to CNY"
                                 if (pcode.startswith("us") and not fx)
                                 else "local history for the ETF or the proxy "
                                      "is missing")
            info.append(item)
            continue

        etf_start = etf_rows_raw[0]["d"]
        # 对账用**原始行**：清洗过的行已经把坏段落裁掉了，
        # "哪一年对不上账"这个问题就问不出来了。
        etf_px_raw = _price_map(etf_rows_raw)
        # 拟合用**干净行**：一条坏价会把斜率带偏。
        etf_px = _price_map(_clean_rows(etf_rows_raw))
        px_map = dict(px)
        # 与跟踪指数对账：找出行情坏掉的年份，把 ETF 的可信起点定在
        # 最后一个对不上账的年份之后（那之前的行情由代理补齐）。
        bad_years = _unreconciled_years(etf_px_raw, px_map)
        trusted = _trusted_start(etf_px_raw, px_map) or etf_start
        fit = _fit_drift(etf_px, px_map, start=trusted)
        if fit is None:
            item.update({"status": "rejected",
                         "reason": "重叠样本不足，无法拟合相对漂移",
                         "reason_en": "not enough overlapping history to fit "
                                      "the relative drift"})
            info.append(item)
            continue

        ref = trusted if trusted in px_map else max(
            (d for d in px_map if d < trusted), default=None)
        if ref is None or not px_map.get(ref):
            item.update({"status": "rejected",
                         "reason": "代理历史不早于 ETF 的可信起点，接不上",
                         "reason_en": "the proxy does not start before the "
                                      "ETF's trusted start, nothing to stitch"})
            info.append(item)
            continue

        seam_years = _years_between(px[0][0], ref)
        # 漂移外推：如果把漂移外推到代理起点，ETF 与代理的比例会差多少。
        # 这是**预测** —— 它回答的是"接上去会不会造出台阶"。
        drift_extrapolation = (1.0 + fit["drift"]) ** seam_years - 1.0
        scale = etf_px_raw.get(trusted, 0.0) / px_map[ref]
        head = [(d, p * scale) for d, p in px if d < trusted]
        # 实测接缝跳变：拼接之后接缝处**真的**跳了多少（一步）。
        # 这是**观测** —— 它回答的是"接上去之后台阶到底有多大"。
        # 两个数不是一回事，所以名字也不该混用。
        measured_seam = _measured_seam_jump(head, etf_px_raw, trusted)
        # 风险侧对照表（第二轮审查第 6 条要的 7 项）：
        # 长期收益接近不等于风险特征接近 —— 波动、回撤、极端行情
        # 都要看。这张表只描述，不参与采纳决策（门槛见下面的采纳/拒绝）。
        risk_view = risk_profile.compare(etf_px, px_map, start=trusted)
        item.update({
            "etf_listed": etf_start,
            "trusted_start": trusted,
            "unreconciled_years": bad_years,
            "trimmed_days": sum(1 for d in etf_px_raw if d < trusted),
            "proxy_start": px[0][0],
            "proxy_end": px[-1][0],
            "overlap_start": fit["start"],
            "overlap_end": fit["end"],
            "overlap_days": fit["n"],
            "drift": fit["drift"],
            # 年化跟踪误差只有**一个**来源：日收益差的标准差年化
            # （`core.risk_profile`）。漂移拟合的残差是水平差，量纲不同，
            # 不能拿来冒充跟踪误差 —— 它单独叫 `residual_deviation`。
            "tracking_error_annual": risk_view.get("tracking_error_annual"),
            "residual_deviation": fit.get("residual_deviation"),
            "seam_years": seam_years,
            # 漂移外推（预测）：把漂移外推到代理起点，比例会差多少。
            "drift_extrapolation": drift_extrapolation,
            # 实测接缝跳变（观测）：拼接后接缝处真的跳了多少（一步）。
            "measured_seam_jump": measured_seam,
            "scale": scale,
            # 两段行情各自的体检结果 —— 代理链现在也过清洗管道，
            # 脏了多少行要能查得到，而不是默默裁掉。
            "etf_quality": _quality_of(etf, data_dir),
            "proxy_quality": _quality_of(pcode, data_dir),
            "risk_profile": risk_view,
        })
        if abs(fit["drift"]) > MAX_DRIFT:
            item["status"] = "rejected"
            item["reason"] = ("相对漂移 %+.2f%%/年 超过门槛 ±%.0f%%/年，接缝会造出假台阶"
                              % (fit["drift"] * 100, MAX_DRIFT * 100))
            item["reason_en"] = ("relative drift %+.2f%%/yr exceeds the ±%.0f%%/yr "
                                 "limit; the seam would fake a jump"
                                 % (fit["drift"] * 100, MAX_DRIFT * 100))
        elif abs(drift_extrapolation) > MAX_SEAM:
            item["status"] = "rejected"
            item["reason"] = ("预期接缝差 %+.1f%%（漂移外推）超过门槛 ±%.0f%%"
                              % (drift_extrapolation * 100, MAX_SEAM * 100))
            item["reason_en"] = ("expected seam difference %+.1f%% (drift "
                                 "extrapolation) exceeds the ±%.0f%% limit"
                                 % (drift_extrapolation * 100, MAX_SEAM * 100))
        else:
            if not head:
                item["status"] = "rejected"
                item["reason"] = "代理历史没有早于 ETF 可信起点的部分"
                item["reason_en"] = ("the proxy has no history before the ETF's "
                                     "trusted start")
            else:
                item["status"] = "accepted"
                item["reason"] = ("相对漂移 %+.2f%%/年，预期接缝差 %+.1f%%（漂移外推），"
                                  "实测接缝跳变 %+.2f%%"
                                  % (fit["drift"] * 100, drift_extrapolation * 100,
                                     (measured_seam or 0.0) * 100))
                item["reason_en"] = ("relative drift %+.2f%%/yr, expected seam "
                                     "difference %+.1f%% (drift extrapolation), "
                                     "measured seam jump %+.2f%%"
                                     % (fit["drift"] * 100, drift_extrapolation * 100,
                                        (measured_seam or 0.0) * 100))
                px_series[etf] = head
        info.append(item)

    return px_series, info


def trim_untrusted(series: Dict[str, List[tuple]], info: List[Dict]
                   ) -> Dict[str, List[tuple]]:
    """把 ETF 里"与跟踪指数对不上账"的那段历史裁掉。

    裁掉的部分不是填前值补齐，而是由 ``prepare()`` 算出的代理序列接上
    （见 ``stitch``）。如果代理被拒绝，这段历史就诚实地空着 —— 宁可少投，
    也不虚构一段自己都说不清的行情。
    """
    out = {c: list(rows) for c, rows in series.items()}
    for item in info:
        code = item.get("code")
        trusted = item.get("trusted_start")
        if not code or not trusted or code not in out:
            continue
        rows = out[code]
        keep = [r for r in rows if r[0] >= trusted]
        if len(keep) != len(rows) and keep:
            out[code] = keep
    return out


def stitch(series: Dict[str, List[tuple]],
           px_series: Dict[str, List[Tuple[str, float]]]) -> Dict[str, List[tuple]]:
    """把代理历史接到 ETF 真实历史之前（价格连续，接缝不跳变）。"""
    out = {c: list(rows) for c, rows in series.items()}
    for etf, head in px_series.items():
        if etf not in out or not head:
            continue
        out[etf] = head + out[etf]
    return out


def facts(data_dir: str, fx=None) -> Dict:
    """代理机制的完整事实（供报告直接引用，不需要调用方再算一遍）。"""
    px_series, info = prepare(data_dir, fx)
    accepted = [i for i in info if i["status"] == "accepted"]
    rejected = [i for i in info if i["status"] != "accepted"]
    return {
        "candidates": info,
        "accepted": [i["code"] for i in accepted],
        "rejected": [{"code": i["code"], "proxy": i["proxy"],
                      "reason": i["reason"],
                      "reason_en": i.get("reason_en", "")}
                     for i in rejected],
        "no_proxy": [{"code": c, "reason": r,
                      "reason_en": NO_PROXY_EN.get(c, "")}
                     for c, r in sorted(NO_PROXY.items())],
        "untrusted": [{"code": i["code"], "trusted_start": i.get("trusted_start"),
                       "trimmed_days": i.get("trimmed_days", 0),
                       "unreconciled_years": [y["year"] for y in
                                              (i.get("unreconciled_years") or [])]}
                      for i in info if (i.get("trimmed_days") or 0) > 0],
        "thresholds": {"max_drift": MAX_DRIFT, "max_seam": MAX_SEAM,
                       "min_overlap": MIN_OVERLAP,
                       "max_annual_diff": MAX_ANNUAL_DIFF},
    }
