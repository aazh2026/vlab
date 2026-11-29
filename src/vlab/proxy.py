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
   做最小二乘拟合，斜率就是**相对漂移**（两者每年差多少个百分点）。
   代理只补上市前的历史，所以要把漂移外推回代理起点，算出**预期接缝跳变**；
   漂移太大就**拒绝**这个映射 —— 宁可留成现金缺口，也不造假的收益台阶。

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

======================================  ============  ==============  ==========
映射                                     相对漂移        预期接缝跳变      结论
======================================  ============  ==============  ==========
sh510300 ← 沪深300指数                   -0.75%/年      -7.0%          采纳
sh510880 ← 中证红利指数                   +0.02%/年      +0.1%          采纳
sh513100 ← 纳指100                        -0.16%/年      -2.0%          采纳
sh518880 ← 黄金ETF（美元）                -0.01%/年      -0.1%          采纳
sh512890 ← 中证红利指数                   +3.38%/年      +41.8%         拒绝
======================================  ============  ==============  ==========

被拒绝的是红利低波（sh512890）：它跟踪的是低波红利，中证红利指数复现不了，
在窗口 B 早期有 25% 的目标权重投不出去 —— 这个缺口**如实披露**，不假装有代理。

对账把两个 ETF 的坏前缀裁掉了（sh510880 裁掉 2009–2014 共 1448 个交易日，
sh510300 裁掉 2014 共 633 个交易日），裁掉的缺口由上面的代理接上。
"""

from __future__ import annotations

import json
import math
import os
from typing import Dict, List, Optional, Tuple

from .engine import _fx_series, _years_between

#: 候选映射：ETF → (代理标的, 股息假设(年化), 口径说明)
CANDIDATES: Dict[str, Tuple[str, float, str]] = {
    "sh510300": ("ixsh000300", 0.030, "跟踪同一指数（沪深300）"),
    "sh510880": ("ixsh000922", 0.045, "同为红利策略"),
    "sh512890": ("ixsh000922", 0.045, "同为红利策略，但低波筛选无法用指数复现"),
    "sh513100": ("usQQQ.OQ", 0.0, "跟踪同一指数（纳指100），美元报价按汇率折人民币"),
    "sh518880": ("usGLD.OQ", 0.0, "同一资产（黄金现货），美元报价按汇率折人民币"),
}

#: 采纳门槛：相对漂移 ≤ 2%/年，且预期接缝跳变 ≤ 30%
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
    """读本地缓存的原始行情行（``[{"d": ..., "c": ...}, ...]``）。"""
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


def _proxy_prices(code: str, data_dir: str, fx: Dict[str, float],
                  dividend_yield: float) -> List[Tuple[str, float]]:
    """代理用的价格序列：原始报价 + 股息全收益近似 + 汇率换算。

    顺序很重要：股息近似作用在**美元原始报价**上，汇率换算放在最后
    （换算与复利可交换，结果一致）。
    """
    rows = _read_rows(code, data_dir)
    if not rows:
        return []
    col = [(r["d"], float(r["c"])) for r in rows]
    if dividend_yield > 0:
        base = col[0][0]
        col = [(d, p * (1.0 + dividend_yield) ** _years_between(base, d)) for d, p in col]
    if code.startswith("us"):
        if not fx:
            return []
        rates = _fx_series([d for d, _ in col], fx)
        col = [(d, p * r) if r else (d, p) for (d, p), r in zip(col, rates)]
    return col


def _fit_drift(a: Dict[str, float], b: Dict[str, float],
               start: Optional[str] = None) -> Optional[Dict]:
    """对 ``log(A/B)`` 做最小二乘拟合 → 相对漂移（每年）。"""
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
    return {
        "n": n,
        "start": xs[0],
        "end": xs[-1],
        "slope": slope,
        "drift": math.exp(slope) - 1.0,
    }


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


def prepare(data_dir: str, fx: Optional[Dict[str, float]] = None
            ) -> Tuple[Dict[str, List[Tuple[str, float]]], List[Dict]]:
    """算出可采纳的代理序列，以及每个候选的完整判定记录。

    返回 ``(px_series, info)``：

    * ``px_series`` —— ``{etf: [(date, px), ...]}``，**上市之前**的代理历史
      （已按上市日价格等比缩放，接缝连续）
    * ``info`` —— 每个候选的判定（采纳 / 拒绝 + 原因 + 实测漂移与接缝跳变）
    """
    fx = fx or {}
    px_series: Dict[str, List[Tuple[str, float]]] = {}
    info: List[Dict] = []

    for etf in sorted(CANDIDATES):
        pcode, div_yield, note = CANDIDATES[etf]
        item: Dict = {"code": etf, "proxy": pcode, "note": note,
                      "dividend_assumption": div_yield}
        etf_rows = _read_rows(etf, data_dir)
        px = _proxy_prices(pcode, data_dir, fx, div_yield)
        if not etf_rows or not px:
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

        etf_start = etf_rows[0]["d"]
        etf_px = {r["d"]: float(r["c"]) for r in etf_rows}
        px_map = dict(px)
        # 与跟踪指数对账：找出行情坏掉的年份，把 ETF 的可信起点定在
        # 最后一个对不上账的年份之后（那之前的行情由代理补齐）。
        bad_years = _unreconciled_years(etf_px, px_map)
        trusted = _trusted_start(etf_px, px_map) or etf_start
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
        seam = (1.0 + fit["drift"]) ** seam_years - 1.0
        scale = etf_px.get(trusted, 0.0) / px_map[ref]
        item.update({
            "etf_listed": etf_start,
            "trusted_start": trusted,
            "unreconciled_years": bad_years,
            "trimmed_days": sum(1 for d in etf_px if d < trusted),
            "proxy_start": px[0][0],
            "proxy_end": px[-1][0],
            "overlap_start": fit["start"],
            "overlap_end": fit["end"],
            "overlap_days": fit["n"],
            "drift": fit["drift"],
            "seam_years": seam_years,
            "seam_jump": seam,
            "scale": scale,
        })
        if abs(fit["drift"]) > MAX_DRIFT:
            item["status"] = "rejected"
            item["reason"] = ("相对漂移 %+.2f%%/年 超过门槛 ±%.0f%%/年，接缝会造出假台阶"
                              % (fit["drift"] * 100, MAX_DRIFT * 100))
            item["reason_en"] = ("relative drift %+.2f%%/yr exceeds the ±%.0f%%/yr "
                                 "limit; the seam would fake a jump"
                                 % (fit["drift"] * 100, MAX_DRIFT * 100))
        elif abs(seam) > MAX_SEAM:
            item["status"] = "rejected"
            item["reason"] = ("预期接缝跳变 %+.1f%% 超过门槛 ±%.0f%%"
                              % (seam * 100, MAX_SEAM * 100))
            item["reason_en"] = ("expected seam jump %+.1f%% exceeds the ±%.0f%% "
                                 "limit" % (seam * 100, MAX_SEAM * 100))
        else:
            head = [(d, p * scale) for d, p in px if d < trusted]
            if not head:
                item["status"] = "rejected"
                item["reason"] = "代理历史没有早于 ETF 可信起点的部分"
                item["reason_en"] = ("the proxy has no history before the ETF's "
                                     "trusted start")
            else:
                item["status"] = "accepted"
                item["reason"] = ("相对漂移 %+.2f%%/年，预期接缝跳变 %+.1f%%"
                                  % (fit["drift"] * 100, seam * 100))
                item["reason_en"] = ("relative drift %+.2f%%/yr, expected seam "
                                     "jump %+.1f%%"
                                     % (fit["drift"] * 100, seam * 100))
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


def facts(data_dir: str, fx: Optional[Dict[str, float]] = None) -> Dict:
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
