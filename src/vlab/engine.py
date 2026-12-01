# -*- coding: utf-8 -*-
"""回测引擎 / Backtest engine.

本模块只依赖 Python 标准库，可以在完全离线的情况下用合成数据测试。

三个历史缺陷（已修复，且各有回归测试钉死）
============================================

**BUG-1 跨市场休市日未对齐**
    A 股与美股休市日不同。若直接按各自日期取值再求交/求并，
    缺失报价的交易日会把持仓估值记为 0，产生 -90% 的荒谬回撤。
    *修复*：``align()`` 以统一交易日轴做 forward-fill，上市前填 ``None``。

**BUG-2 货币 ETF 收益蒸发**
    交易型货币基金（如 sh511990）净值恒为 100，收益以份额形式派发，
    价格序列里根本看不到。若不做处理，"全现金"策略年化会是 0%，
    而真实水平约 1.67%。
    *修复*：``synthesize_money_market()`` 按 1.8% 年化合成累积曲线。

**BUG-3 权重过度归一化（最严重）**
    早期若把"目标权重"归一到 1，未上市资产拿不到价格，其权重会
    被挤到少数可交易资产上，导致 2008 年出现虚假的 -30% 单年跌幅。
    *修复*：``normalize_weights()`` 只在总权重 <= 1 时按比例缩放，
    剩余部分**留在现金**；绝不把超额权重强行分配给可交易资产。

诚实性约束
==========
``backtest()`` 只在资产**当日有价格**时才允许建仓，未上市资产不参与
成交。回测区间起点必须晚于所有标的首个交易日，否则结果不可信
（见 ``vlab.windows.WINDOWS``）。
"""
from __future__ import annotations

import os
from datetime import date
from decimal import Decimal
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import guard
from .core import quality
from .core import validation
from .core.account import AccountState
from .core.decision import (
    DECISION_HOLD,
    DECISION_LIQUIDATE,
    DECISION_REBALANCE,
    StrategyDecision,
    to_decision,
)
from .core.errors import ValidationError
from .core.provenance import (
    PROVENANCE_ACTUAL,
    PROVENANCE_PROXY,
    PROVENANCE_SYNTHETIC,
)
from .metrics import summarize, TRADING_DAYS
from .semantics import DEFAULT_SEMANTICS, Semantics, semantics_of

# --------------------------------------------------------------------------
# 资产池
# --------------------------------------------------------------------------
# (code, 中文名, 资产类别, 年化分红率)
# 年化分红率用于把美股"原始价格"近似为"全收益"序列。
UNIVERSE: List[tuple] = [
    ("sh510300", "沪深300ETF", "cn_equity", 0.0),
    ("sh510880", "红利ETF", "dividend", 0.0),
    ("sh512890", "红利低波", "dividend", 0.0),
    ("sh512800", "银行ETF", "dividend", 0.0),
    ("sh518880", "黄金ETF", "gold", 0.0),
    ("sh511010", "国债ETF", "bond", 0.0),
    ("sh511990", "货币ETF", "cash", 0.0),
    ("sh513100", "纳指ETF", "us_equity", 0.0),
    ("usSPY.OQ", "标普500", "us_equity", 0.013),
    ("usXLF.OQ", "美股金融", "dividend", 0.022),
    ("usQQQ.OQ", "纳指100", "us_equity", 0.006),
    ("usAGG.OQ", "美债", "bond", 0.020),
    ("usGLD.OQ", "美股黄金", "gold", 0.0),
    ("usSLV.OQ", "白银", "metal", 0.0),
    ("usIWM.OQ", "罗素2000", "us_equity", 0.014),
    ("usUUP.OQ", "美元指数", "fx", 0.0),
    # 指数（用于长周期代理：这些指数的上市日早于对应 ETF）
    ("ixsh000300", "沪深300指数", "index", 0.0),
    ("ixsh000922", "中证红利", "index", 0.0),
    ("ixsh000015", "上证红利", "index", 0.0),
    ("ixsh000905", "中证500", "index", 0.0),
]

NAME: Dict[str, str] = {c: n for c, n, _k, _y in UNIVERSE}
CLS: Dict[str, str] = {c: k for c, _n, k, _y in UNIVERSE}
DIVY: Dict[str, float] = {c: y for c, _n, _k, y in UNIVERSE}

#: 资产类别 -> 中文标签（文档与面板用；避免到处硬写字符串）
CLASS_LABELS_ZH: Dict[str, str] = {
    "cn_equity": "A股宽基",
    "dividend": "红利",
    "gold": "黄金",
    "bond": "债券",
    "cash": "现金",
    "us_equity": "美股",
    "metal": "金属",
    "fx": "汇率",
    "index": "指数",
}

#: 货币 ETF 的合成年化收益率（BUG-2 的修复参数）
MONEY_MARKET_APY = 0.018

#: 资产类别 -> 英文标签（面板的 EN 模式用；缺了就会在英文页面露中文）
CLASS_LABELS_EN: Dict[str, str] = {
    "cn_equity": "China broad equity",
    "dividend": "Dividend",
    "gold": "Gold",
    "bond": "Bond",
    "cash": "Cash",
    "us_equity": "US equity",
    "metal": "Metal",
    "fx": "FX",
    "index": "Index",
}

#: 缓存里拿不到可用行情的原因 -> 人话（报告与 CLI 都用它，别到处硬写）
CACHE_REASONS_ZH: Dict[str, str] = {
    "no_cache": "本地没有这个标的的缓存（抓取没抓到？）",
    "unreadable": "缓存文件读不了（坏了或被截断）",
    "empty": "缓存文件是空的",
    "sanitized_away": "整段行情被清洗规则裁掉了（脏前缀吃光了）",
    "dropped_by_proxy": "与跟踪指数对不上账，整段被裁掉了",
}

#: 同上，英文版。面板 EN 模式要显示**同一件事** ——
#: 少了这张表，英文读者看到的就是"半个理由"。
CACHE_REASONS_EN: Dict[str, str] = {
    "no_cache": "no local cache for this ticker (the fetch missed it?)",
    "unreadable": "the cache file cannot be read (corrupt or truncated)",
    "empty": "the cache file is empty",
    "sanitized_away": "the whole series was cut by the sanitizer (a dirty prefix ate it)",
    "dropped_by_proxy": "it does not reconcile with its tracking index; that run was cut",
}

#: Steve 当前建议配置（2026-11）
STRATEGY_CURRENT: Dict[str, float] = {
    "sh511990": 0.15,   # 货币 流动层
    "sh511010": 0.20,   # 国债 锁息层
    "sh512890": 0.25,   # 红利低波 红利层
    "usXLF.OQ": 0.05,   # 美股金融 红利补充
    "sh510300": 0.15,   # 沪深300 宽基
    "sh513100": 0.05,   # 纳指ETF
    "sh518880": 0.10,   # 黄金
    "usUUP.OQ": 0.05,   # 美元 对冲
}

#: 黄金分档择时：(金价上限美元, 黄金目标权重)
GOLD_BANDS: List[tuple] = [(3000, 0.15), (3300, 0.10), (3600, 0.05), (4000, 0.0)]

#: 默认交易成本
DEFAULT_FEE_BPS = 5.0
DEFAULT_SLIP_BPS = 3.0

#: 策略函数的类型别名。**新契约**要求返回
#: :class:`vlab.core.decision.StrategyDecision`（不动 / 再平衡 / 清仓）；
#: 旧的权重字典写法仍被接受一个版本（带 FutureWarning），``None`` 不再接受。
WeightsFn = Callable[..., Any]


# --------------------------------------------------------------------------
# 数据准备
# --------------------------------------------------------------------------
def _years_between(d0: str, d1: str) -> float:
    """两个 YYYY-MM-DD 之间的大致年数（按月精确计算）。"""
    y = int(d1[:4]) - int(d0[:4])
    m = (int(d1[5:7]) - int(d0[5:7])) / 12.0
    return y + m


def synthesize_money_market(rows: List[dict], apy: float = MONEY_MARKET_APY) -> List[tuple]:
    """把货币 ETF 的恒定净值合成为累积收益曲线。

    输入 ``rows`` 为 ``[{"d": "2019-01-02", "c": 100.0}, ...]``，
    输出 ``[("2019-01-02", 100.0), ...]``，按年化 ``apy`` 复利增长。
    """
    if not rows:
        return []
    base = rows[0]["d"]
    return [
        (r["d"], 100.0 * (1.0 + apy) ** _years_between(base, r["d"]))
        for r in rows
    ]


def apply_dividend_approx(rows: List[dict], annual_yield: float) -> List[tuple]:
    """把价格序列近似为全收益序列（按固定年化分红率复利调整）。

    仅用于美股标的。这是一个**近似**，不是精确的股息再投资，
    因此所有基于它的长期结论都带有已知偏差 —— 详见 README 的局限性章节。
    """
    if not rows or annual_yield <= 0:
        return [(r["d"], float(r["c"])) for r in rows]
    base = rows[0]["d"]
    return [
        (r["d"], float(r["c"]) * (1.0 + annual_yield) ** _years_between(base, r["d"]))
        for r in rows
    ]



# --------------------------------------------------------------------------
# 汇率（多币种对表）
# --------------------------------------------------------------------------
#: 本位币：组合、报告、账本一律用人民币计价。
BASE_CURRENCY = "CNY"

#: 标的 → 计价货币（ISO 4217）。运行时**只认这张表**。
#:
#: 以前靠代码前缀猜（``FX_PREFIXES = ("us",)``）：猜错一次，美元价就会
#: 原样混进人民币组合，而且没有任何地方会知道。改成写死之后，
#: 新标的进表时顺手补一行，比事后猜错便宜得多。
#:
#: 代码前缀只保留为**导入时的默认值建议**（见 ``currency_of``）——
#: 运行时依据、前缀建议、两者不一致，三件事必须分得开。
ASSET_CURRENCY: Dict[str, str] = {
    # A 股 ETF（人民币计价）
    "sh510300": "CNY", "sh510880": "CNY", "sh512890": "CNY",
    "sh512800": "CNY", "sh518880": "CNY", "sh511010": "CNY",
    "sh511990": "CNY", "sh513100": "CNY",
    # 美股 ETF（美元计价）
    "usSPY.OQ": "USD", "usXLF.OQ": "USD", "usQQQ.OQ": "USD",
    "usAGG.OQ": "USD", "usGLD.OQ": "USD", "usSLV.OQ": "USD",
    "usIWM.OQ": "USD", "usUUP.OQ": "USD",
    # 指数代理（人民币计价）
    "ixsh000300": "CNY", "ixsh000922": "CNY",
    "ixsh000015": "CNY", "ixsh000905": "CNY",
}

#: 旧接口留下的常量：现在已经**不用它做运行时判断**，
#: 只在导入新标的时当"默认值建议"。
FX_PREFIXES = ("us",)


def currency_of(code: str) -> Tuple[str, bool]:
    """这个标的以什么货币计价。

    返回 ``(币种, 是不是表里写死的)``：

    * 表里有 → 用表里的，返回 ``True``；
    * 表里没有 → 按代码前缀**建议**一个币种，返回 ``False``。
      这时这个币种是**推断**出来的，用的人必须知道它是推断 ——
      状态表里会原样记下来，不假装它是确定的。

    （``docs/methodology/FX_CONVERSION.md`` §3.2：前缀只作导入建议，
    不作运行时依据。）
    """
    c = ASSET_CURRENCY.get(code)
    if c:
        return c, True
    if code.lower().startswith(FX_PREFIXES):
        return "USD", False
    return BASE_CURRENCY, False


def load_fx_meta(data_dir: str, base: str = "USD",
                 quote: str = "CNY") -> Dict:
    """汇率缓存的**来源**（``fx_usdcny_meta.json``）。

    为什么单独要一个文件：汇率有两个源（ECB 参考汇率 / Yahoo `CNY=X`），
    两者数字不同、性格也不同（ECB 只在工作日更新，Yahoo 是离岸价）。
    文档里"汇率来自哪里"那句话必须跟**实际抓到的那个源**一致 ——
    写死的来源会变成谎话。

    缓存是旧版本、还没有这个文件时，返回空 dict（来源未知）——
    宁可说"不知道"，也不猜。
    """
    import json as _json
    import os as _os

    path = _os.path.join(data_dir, "fx_%s%s_meta.json"
                         % (base.lower(), quote.lower()))
    if not _os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            meta = _json.load(f)
    except Exception:
        return {}
    return meta if isinstance(meta, dict) else {}


def load_fx_table(data_dir: str) -> Tuple[Any, Dict]:
    """读出缓存里**全部**货币对，返回 ``(汇率表, 元信息)``。

    缓存文件名就是货币对：``fx_usdcny.json`` = USD→CNY，
    ``fx_eurcny.json`` = EUR→CNY。

    以前只有一条 USD/CNY，汇率与"哪一组货币对"被焊死在一个字典里 ——
    加第二组货币就得把整套接口重写。现在汇率是**表里的一行**，
    表里可以放任意多组货币对。

    元信息里记着：每个对有几个点、从哪天到哪天、来源是谁，
    以及**有多少行是坏数据被丢掉**。汇率为 0 或者解析不出来，
    是**坏数据**，不是"没有汇率" —— 两者必须分开说。
    """
    import json as _json
    import os as _os

    from .core.currency import FxRate, InMemoryFxTable

    meta: Dict = {"pairs": {}, "skipped_rows": 0, "skipped_files": []}
    try:
        names = sorted(_os.listdir(data_dir))
    except OSError:
        return InMemoryFxTable(), meta
    all_rows: List[FxRate] = []
    for name in names:
        if not (name.startswith("fx_") and name.endswith(".json")):
            continue
        stem = name[3:-5]
        if len(stem) != 6 or not stem.isalpha():
            continue
        base, quote = stem[:3].upper(), stem[3:].upper()
        try:
            with open(_os.path.join(data_dir, name)) as f:
                rows = _json.load(f)
        except Exception:
            meta["skipped_files"].append(name)
            continue
        pmeta = load_fx_meta(data_dir, base, quote)
        source_id = pmeta.get("source")
        retrieved = pmeta.get("retrieved_at")
        n_bad = 0
        n_ok = 0
        first = last = ""
        for r in rows or []:
            try:
                d = date.fromisoformat(str(r["d"]))
                rate = Decimal(str(r["c"]))
            except Exception:
                n_bad += 1
                continue
            if rate <= 0:
                # 汇率为 0 是坏数据（汇率不可能是 0），不是"缺失"。
                n_bad += 1
                continue
            try:
                all_rows.append(FxRate(base_currency=base, quote_currency=quote,
                                        rate_date=d, rate=rate,
                                        source_id=source_id,
                                        retrieved_at=retrieved))
            except Exception:
                n_bad += 1
                continue
            n_ok += 1
            if not first:
                first = d.isoformat()
            last = d.isoformat()
        meta["pairs"]["%s/%s" % (base, quote)] = {
            "base_currency": base, "quote_currency": quote,
            "n_points": n_ok, "start": first, "end": last,
            "source": source_id or "unknown",
            "n_skipped": n_bad,
        }
        meta["skipped_rows"] += n_bad
    # 一次建表（逐行 add 会反复重建索引，6000 行就是 6000 次重建）。
    return InMemoryFxTable(all_rows), meta


def load_fx(data_dir: str) -> Dict[str, float]:
    """读取缓存的 USDCNY 汇率，返回 ``{date: rate}``（旧接口，向后兼容）。

    取不到就是空 dict —— **调用方必须自己披露这个退化**，不能静默。
    新代码请直接用 ``load_fx_table``：它能同时报告"哪一组货币对"、
    来源、坏数据行数与陈旧度。
    """
    import json as _json
    import os as _os

    path = _os.path.join(data_dir, "fx_usdcny.json")
    if not _os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            rows = _json.load(f)
    except Exception:
        return {}
    out: Dict[str, float] = {}
    for r in rows or []:
        try:
            out[r["d"]] = float(r["c"])
        except Exception:
            continue
    return out


def convert_to_base_currency(series: List[tuple], currency: str,
                             table: Any,
                             base: str = BASE_CURRENCY) -> Tuple[List[tuple], Dict]:
    """把一条外币价格序列换算成本位币。返回 ``(换算后的序列, 状态)``。

    **没有汇率的日子不进这条序列。**

    以前是 ``px * rate if rate else px`` —— 拿不到汇率就把美元原价
    当人民币价塞进去，于是"美元涨了 3%"和"汇率变了 3%"被当成同一件事，
    而组合里两种单位的价格被加在一起算收益。

    现在拿不到汇率的那一天**没有本位币价格**：这一天不参与收益计算
    （``align`` 会用上一个已知价格补上，单位始终一致），
    并且被记进状态表 —— 缺了多少天、缺在哪一段、用的哪条汇率，
    必须能被报告出来。

    状态表里的键：

    ``currency`` / ``base_currency`` / ``pair`` / ``n_days`` /
    ``n_converted`` / ``n_missing`` / ``missing_first`` / ``missing_last`` /
    ``n_stale`` / ``max_stale_days`` / ``rate_date_first`` / ``rate_date_last`` /
    ``source_id`` / ``cross_pairs``
    """
    out: List[tuple] = []
    missing: List[str] = []
    stale_days = 0
    n_stale = 0
    rate_first = rate_last = ""
    source_id = None
    cross: List[str] = []
    for d, px in series:
        try:
            as_of = date.fromisoformat(str(d))
        except Exception:
            missing.append(str(d))
            continue
        hit = table.lookup(currency, base, as_of) if table is not None else None
        if hit is None:
            missing.append(str(d))
            continue
        out.append((d, px * float(hit.rate)))
        if hit.stale_days > stale_days:
            stale_days = hit.stale_days
        if hit.is_stale:
            n_stale += 1
        if not rate_first:
            rate_first = hit.rate_date.isoformat()
        rate_last = hit.rate_date.isoformat()
        if hit.source_id and not source_id:
            source_id = hit.source_id
        if len(hit.path) > 1:
            for r in hit.path:
                tag = "%s/%s" % (r.base_currency, r.quote_currency)
                if tag not in cross:
                    cross.append(tag)
    status = {
        "currency": currency,
        "base_currency": base,
        "pair": "%s/%s" % (currency, base),
        "n_days": len(series),
        "n_converted": len(out),
        "n_missing": len(missing),
        "missing_first": missing[0] if missing else "",
        "missing_last": missing[-1] if missing else "",
        "n_stale": n_stale,
        "max_stale_days": stale_days,
        "rate_date_first": rate_first,
        "rate_date_last": rate_last,
        "source_id": source_id or "",
        "cross_pairs": cross,
    }
    return out, status


def _fx_series(dates: Sequence[str], fx: Dict[str, float]) -> List[Optional[float]]:
    """把汇率对齐到交易日轴（forward-fill；缺失日不虚构）。"""
    if not fx:
        return [None] * len(dates)
    keys = sorted(fx)
    out: List[Optional[float]] = []
    ki = 0
    last = None
    for d in dates:
        while ki < len(keys) and keys[ki] <= d:
            last = fx[keys[ki]]
            ki += 1
        out.append(last)
    return out


def default_data_dir() -> str:
    """仓库自带的行情缓存目录（``<repo>/data``）。"""
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "data",
    )


#: 单日涨跌幅超过这个比例（对数收益）就不可能是正常行情 —— 成熟的 ETF 与指数
#: 不会一天涨跌 65%。这种日子一定是复权/拆分留下的伪影，它之前的整段历史
#: 都失去了可比性：按 10:1 拆分调整过的价格会把拆分当天变成 -90% 的假崩盘。
#:
#: 规则本身住在 ``vlab.core.quality``（只有一份），这里只是转出去 ——
#: 引擎的读入口与落地层的打标口径**不会漂移**。
IMPOSSIBLE_MOVE = quality.IMPOSSIBLE_MOVE


def _sanitize_rows(rows: List[dict]) -> List[dict]:
    """丢掉两类不可信的历史（脏数据防线）。

    1. **非正价格**：前复权序列在极端分红/拆分历史上会算出负价格；负价一旦
       进入回测，净值曲线会失真到无法解释。
    2. **不可能的单日跳变**：一天涨跌超过 ±65% 的日子是复权伪影，它之前的
       整段历史（以及它当天）都不可信。

    处理方式都是「丢掉前面那一整段」，而不是就地填前值 —— 填前值等于凭空
    造出一段"没涨没跌"的行情，那是本项目最讨厌的那种谎话。缺口要么由指数
    代理补齐（见 ``vlab.proxy``），要么就诚实地空着。

    **这里只管"读的时候裁掉不可信段"**；这些行本身并没有被销毁 ——
    落地层（``vlab.infrastructure.market_data``）会把它们逐行打上
    ``quality_status`` 存进 ``market_quotes``，不可信的标 ``QUARANTINED``、
    跳变日标 ``SUSPECT``。**引擎的读入口行为一个字都没变**，
    变的是"那段数据还在，只是不参与计算"这件事查得到、说得出来。

    判定规则只实现一次，见 :func:`vlab.core.quality.untrusted_cut`。
    """
    cut = quality.untrusted_cut(rows)
    return rows[cut:] if cut else rows


def raw_span(data_dir: Optional[str] = None, code: str = "") -> Optional[Dict]:
    """某个标的在**原始缓存**里的起止日与点数（未经任何加工）。

    为什么需要它
    ------------
    ``load_series()`` 出来的序列是**加工后**的：脏前缀被裁掉了、上市前
    那段可能由指数代理接上、货币 ETF 被合成为累积净值。于是"这个标的
    到底从哪天开始有行情"这个问题，看加工后的序列会得到一个既不是
    上市日、也不是抓取日的答案（往往是代理接上的那一天）。

    文档里"首个交易日"这一列要同时说清两件事，因此这里单独把**原始
    缓存**的区间取出来，让报告自己把两者拼成一句话。

    返回值里的 ``clean_*`` 是**清洗后**（``_sanitize_rows`` 裁掉脏前缀）
    的区间，``dropped`` 是被丢掉的天数 —— 那段数据不是不存在，而是
    不可信，所以它必须被说出来而不是悄悄消失。
    """
    import json as _json
    import os as _os

    if data_dir is None:
        data_dir = default_data_dir()
    if not code:
        return None
    key = code.replace(":", "_").replace(".", "_")
    path = _os.path.join(data_dir, key + ".json")
    if not _os.path.exists(path):
        return None
    try:
        with open(path) as f:
            rows = _json.load(f)
    except Exception:
        return None
    rows = [r for r in (rows or []) if isinstance(r, dict) and r.get("d")]
    if not rows:
        return None
    clean = _sanitize_rows(rows)
    return {"code": code, "first": rows[0]["d"], "last": rows[-1]["d"],
            "n": len(rows),
            "clean_first": clean[0]["d"] if clean else None,
            "clean_last": clean[-1]["d"] if clean else None,
            "clean_n": len(clean),
            "dropped": len(rows) - len(clean)}


def cache_diagnostics(data_dir: Optional[str] = None,
                      codes: Optional[Iterable[str]] = None,
                      series: Optional[Dict[str, List[tuple]]] = None) -> Dict:
    """资产池里**拿不到可用行情**的标的，以及各自的原因。

    为什么必须有它
    --------------
    ``load_series()`` 会静默跳过读不出来的标的；引擎调仓时也会静默跳过
    当天没价格的标的 —— 那份目标权重就变成了现金。**于是结果会变，
    而且没有任何一处会说出来。** 半路断网的 ``vlab fetch`` 正好会造出
    这种局面：报告看起来跟平时一模一样，数字却不是同一个东西算的。

    返回 ``{"unusable": [...]}``，每项是 ``{"code", "name", "reason",
    "reason_zh"}``：

    * ``no_cache``       —— 本地没有这个标的的缓存（抓取没抓到）；
    * ``unreadable``     —— 文件在，但读不出来（坏了 / 被截断）；
    * ``empty``          —— 文件在，但是空的；
    * ``sanitized_away`` —— 清洗规则把整段都裁掉了（脏前缀吃光了）；
    * ``dropped_by_proxy`` —— 与跟踪指数对不上账，整段被裁掉了
      （要传 ``series`` 才判得了）。

    ``sanitized_away`` 和 ``dropped_by_proxy`` 不是"没有数据"，而是"有，
    但不可信" —— 两者的区别要保留：前者要重抓，后者只能换口径。
    """
    import json as _json
    import os as _os

    if data_dir is None:
        data_dir = default_data_dir()
    if codes is None:
        codes = [c for c, *_ in UNIVERSE]
    unusable: List[Dict] = []
    for code in codes:
        key = code.replace(":", "_").replace(".", "_")
        path = _os.path.join(data_dir, key + ".json")
        reason = None
        if not _os.path.exists(path):
            reason = "no_cache"
        else:
            try:
                with open(path) as f:
                    rows = _json.load(f)
            except Exception:
                reason = "unreadable"
            else:
                rows = [r for r in (rows or [])
                        if isinstance(r, dict) and r.get("d")]
                if not rows:
                    reason = "empty"
                elif not _sanitize_rows(rows):
                    reason = "sanitized_away"
                elif series is not None and code not in series:
                    reason = "dropped_by_proxy"
        if reason:
            unusable.append({
                "code": code,
                "name": NAME.get(code, code),
                "name_en": ASSET_NAMES_EN.get(code, code),
                "reason": reason,
                "reason_zh": CACHE_REASONS_ZH.get(reason, reason),
                "reason_en": CACHE_REASONS_EN.get(reason, reason),
            })
    return {"unusable": unusable}


def load_series(codes: Optional[Iterable[str]] = None, data_dir: Optional[str] = None,
                use_fx: bool = True, semantics: str = DEFAULT_SEMANTICS,
                fx_status: Optional[Dict[str, Dict]] = None) -> Dict[str, List[tuple]]:
    """读取本地缓存行情并加工成 ``{code: [(date, close), ...]}``。

    缺货/未上市资产会被自动跳过；调用方需自行确认资产实际可用区间。

    ``use_fx``
        是否把外币计价的资产换算成本位币（人民币）。
        换算走 ``load_fx_table`` 读出来的**多币种对表**；每个标的的币种
        来自 ``ASSET_CURRENCY``（显式表），不靠代码前缀猜。

        **拿不到汇率的那一天没有本位币价格** —— 那一段不参与收益计算
        （``align`` 用上一个已知价格补上，单位始终一致），并被记进
        ``fx_status``：缺多少天、缺在哪一段、用的是哪条汇率、有多陈旧。

        以前是 ``px * rate if rate else px`` —— 拿不到汇率就把美元原价
        当人民币价，于是"美元涨 3%"与"汇率变了 3%"被算成同一件事，
        两种单位的价格被加在一起。

        ``use_fx=False`` 是**显式**的不换算（只给汇率影响对照实验用），
        与"没有汇率缓存"不是一回事。

    ``semantics``
        这份数据允许用哪些东西（见 ``vlab.semantics``）：
        ``reconstructed``（默认，事后重建口径，允许代理补历史）/
        ``investable``（可投口径，只用当时真能买到的行情）/
        ``point_in_time``（时点口径，只用当时已经算得出来的信息）。

        以前这里是一个 ``use_proxy`` 开关 —— 一个名字挂两种意思，
        现在换成**实验语义**：开关管的是"允许哪类行进序列"，
        名字说的是"这份回测声称是什么"。

    ``fx_status``
        可选的输出字典：``{code: 汇率状态}``。外币标的每一个都会有一项，
        本位币标的不会出现（它们没有换算这回事）。
    """
    import json
    import os

    sem: Semantics = semantics_of(semantics)
    if data_dir is None:
        data_dir = default_data_dir()
    codes = list(codes or [c for c, *_ in UNIVERSE])
    out: Dict[str, List[tuple]] = {}
    fx_table = None
    if use_fx:
        fx_table, _fx_meta = load_fx_table(data_dir)
    for c in codes:
        key = c.replace(":", "_").replace(".", "_")
        path = os.path.join(data_dir, key + ".json")
        if not os.path.exists(path):
            continue
        try:
            with open(path) as f:
                rows = json.load(f)
        except Exception:
            continue
        if not rows:
            continue
        rows = _sanitize_rows(rows)
        if not rows:
            continue
        if c == "sh511990":
            out[c] = synthesize_money_market(rows)
        elif DIVY.get(c, 0) > 0:
            out[c] = apply_dividend_approx(rows, DIVY[c])
        else:
            out[c] = [(r["d"], float(r["c"])) for r in rows]

    # ---- 汇率换算：外币价 → 本位币价 ----
    # 换不了的那些天**不进来**，并且被记进状态表（不许静默按原价算）。
    if fx_table is not None:
        for c in list(out.keys()):
            cur, declared = currency_of(c)
            if cur == BASE_CURRENCY:
                continue
            conv, st = convert_to_base_currency(out[c], cur, fx_table)
            st["currency_declared"] = declared
            out[c] = conv
            if fx_status is not None:
                fx_status[c] = st
    elif fx_status is not None:
        fx_status["__no_conversion__"] = {
            "reason": "explicitly_disabled",
            "reason_zh": "本次调用显式关闭了汇率换算（汇率影响对照实验用）",
            "reason_en": "the FX conversion was explicitly disabled for this call "
                         "(the FX-impact control run)",
        }

    # ---- 先对账，再代理 ----
    # 坏行情（与跟踪指数对不上账的前复权段）无论哪种语义都要裁掉 ——
    # 数据不真的东西，多准的代理也救不回来。裁掉的缺口由代理接上（如果
    # 语义允许代理），否则就诚实地空着。
    from . import proxy as PROXY

    px_series, _info = PROXY.prepare(data_dir, fx_table)
    if sem.trim_untrusted:
        out = PROXY.trim_untrusted(out, _info)
    if sem.allow_proxy and px_series:
        out = PROXY.stitch(out, px_series)
    # ---- 入口校验：脏数据不许流进回测 ----
    # 读入口已经把脏前缀裁掉了；走到这里还剩脏价，说明有人绕过裁剪把坏数据
    # 直接递了进来 —— 那就当场炸掉，而不是让净值曲线炸到 1e20 或者让指标
    # 函数把 NaN 悄悄丢掉、报出一份看着能用的假报告。
    validation.validate_series(out, where="load_series")
    return out


def asset_lineage(series: Dict[str, List[tuple]],
                  candidates: Optional[List[Dict]] = None
                  ) -> Dict[str, List[Tuple[str, str]]]:
    """每一行是从哪儿来的：真实行情 / 模型合成 / 代理拼接。

    规则只有三条，写在这里 —— 同一个判断不许散在两个地方：

    * 货币 ETF（``sh511990``）按固定年化收益合成的复利曲线 → ``synthetic``；
    * 有分红近似的标的（``DIVY > 0``）→ ``synthetic``；
    * 被代理接上的那段（上市前，代理被采纳）→ ``proxy``；
    * 其余 → ``actual``。

    汇率换算不改变来源（还是交易所报价，只是换了个单位）。
    """
    proxy_before: Dict[str, str] = {}
    for c in (candidates or []):
        if c.get("status") != "accepted":
            continue
        code = c.get("code")
        trusted = c.get("trusted_start")
        if code and trusted:
            proxy_before[code] = trusted
    out: Dict[str, List[Tuple[str, str]]] = {}
    for code, rows in sorted(series.items()):
        base = (PROVENANCE_SYNTHETIC
                if (code == "sh511990" or DIVY.get(code, 0) > 0)
                else PROVENANCE_ACTUAL)
        trusted = proxy_before.get(code)
        out[code] = [
            (d, PROVENANCE_PROXY if (trusted and d < trusted) else base)
            for d, _px in rows
        ]
    return out


def proxy_facts(data_dir: Optional[str] = None, use_fx: bool = True) -> Dict:
    """指数代理机制的判定结果（采纳 / 拒绝 + 实测漂移），供报告披露。"""
    from . import proxy as PROXY

    if data_dir is None:
        data_dir = default_data_dir()
    fx_table = None
    if use_fx:
        fx_table, _meta = load_fx_table(data_dir)
    return PROXY.facts(data_dir, fx_table)


def align(series: Dict[str, List[tuple]], dates: Sequence[str]) -> Dict[str, List[Optional[float]]]:
    """对齐到统一交易日轴（BUG-1 修复）。

    - 当日有报价 → 用当日价格
    - 当日休市 → forward-fill 上一个有效价格
    - 上市之前   → ``None``（表示不可投资，**不参与估值也不参与成交**）
    """
    mat: Dict[str, List[Optional[float]]] = {}
    for c, rows in series.items():
        s = dict(rows)
        last: Optional[float] = None
        col: List[Optional[float]] = []
        for d in dates:
            if d in s:
                last = s[d]
            col.append(last)
        mat[c] = col
    return mat


#: 标的中文名 -> 英文名（面板 EN 模式用；UNIVERSE 四元组保持不变，英文名旁挂在这里）
ASSET_NAMES_EN = {
    "sh510300": "CSI 300 ETF",
    "sh510880": "Dividend ETF",
    "sh512890": "Dividend low-vol ETF",
    "sh512800": "Bank ETF",
    "sh518880": "Gold ETF",
    "sh511010": "Treasury bond ETF",
    "sh511990": "Money-market ETF",
    "sh513100": "Nasdaq-100 ETF",
    "usSPY.OQ": "S&P 500",
    "usXLF.OQ": "US financials",
    "usQQQ.OQ": "Nasdaq-100",
    "usAGG.OQ": "US aggregate bonds",
    "usGLD.OQ": "US gold",
    "usSLV.OQ": "Silver",
    "usIWM.OQ": "Russell 2000",
    "usUUP.OQ": "US dollar index",
    "ixsh000300": "CSI 300 index",
    "ixsh000922": "CSI Dividend index",
    "ixsh000015": "SSE Dividend index",
    "ixsh000905": "CSI 500 index",
}

def trading_dates(series: Dict[str, List[tuple]]) -> List[str]:
    """从资产序列推出统一交易日轴（所有资产的日期并集）。"""
    s: set = set()
    for rows in series.values():
        for d, _ in rows:
            s.add(d)
    return sorted(s)


def month_ends(dates: Sequence[str],
               calendar: Optional[Sequence[str]] = None) -> set:
    """每个自然月的最后一个交易日。

    月末必须按**日历**判断，不能按被截断的序列判断。

    早先的实现把序列的最后一天无条件当成月末。于是"历史截断"会凭空
    造出一次调仓：数据截止到 11-15，11-15 就成了"月末"；等 12 月的
    行情抓下来，11-15 又不再是月末 —— 同一段历史里**已经发生过的
    交易**随抓取进度变了。样本内参数搜索尤其吃亏：每个训练窗口的
    末端都会被人为触发一次调仓，那个训练窗口切在哪里，样本内结果
    就不一样。

    规则
    ----
    * 给了 ``calendar``（完整交易日历，可以比 ``dates`` 长）：
      只有当日历里**下一个交易日落在另一个自然月**时，这个交易日
      才是月末。日历的最后一个月算不算完整，日历自己答不了，
      所以那一段**不算**月末（宁可少调一次，不凭空造一次）。
    * 没给日历时：按 ``dates`` 自己判断，同样**最后一天不算**月末。

    两种情况下结论都满足同一条不变式：**追加未来行情不得改变已经
    发生的历史交易**（前缀不变性）。
    """
    cal = sorted(set(calendar)) if calendar else sorted(set(dates))
    keep = set(dates)
    out: set = set()
    for i in range(len(cal) - 1):
        if cal[i][:7] != cal[i + 1][:7] and cal[i] in keep:
            out.add(cal[i])
    return out


# --------------------------------------------------------------------------
# 权重处理
# --------------------------------------------------------------------------
def normalize_weights(
    weights: Dict[str, float],
    mat: Dict[str, List[Optional[float]]],
    i: int,
) -> Dict[str, float]:
    """剔除非正权重与当日无价资产，并把总权重收敛到 <= 1（BUG-3 修复）。

    **关键语义**：如果剔除后总权重仍 > 1（例如因剔除导致分母变小），
    按比例缩放到 1；**剩余部分留在现金**，而不是强行分配给可交易资产。
    """
    w = {c: float(v) for c, v in (weights or {}).items() if c in mat and v > 0}
    w = {c: v for c, v in w.items() if mat[c][i] is not None}
    tot = sum(w.values())
    if tot <= 0:
        return {}
    if tot > 1.0:
        w = {c: v / tot for c, v in w.items()}
    return w


def const_weights(weights: Dict[str, float]) -> WeightsFn:
    """返回一个恒定权重的策略函数。

    返回的是**明确决定**：非空权重 = 再平衡；空权重 = 清仓
    （与旧写法"空字典即清仓"口径一致，但现在是显式声明）。
    """

    def fn(d, mat, dates, i):
        if weights:
            return StrategyDecision.rebalance(
                dict(weights), reason="恒定权重")
        return StrategyDecision.liquidate(reason="恒定权重：目标为空")

    return fn


# --------------------------------------------------------------------------
# 回测主循环
# --------------------------------------------------------------------------
def backtest(
    weights_fn: WeightsFn,
    mat: Dict[str, List[Optional[float]]],
    dates: Sequence[str],
    start_cash: float = 1_000_000.0,
    fee_bps: float = DEFAULT_FEE_BPS,
    slip_bps: float = DEFAULT_SLIP_BPS,
    rebal_dates: Optional[Iterable[str]] = None,
    tolerance: float = 0.02,
    cash_apy: float = 0.0,
    calendar: Optional[Sequence[str]] = None,
    initial_state: Optional[AccountState] = None,
    trade_window: Optional[Tuple[str, str]] = None,
) -> Dict:
    """执行一次带回测。

    策略契约（Phase 5b）
    -------------------
    ``weights_fn(d, mat_view, dates_view, i)`` 必须返回一个**明确决定**
    :class:`vlab.core.decision.StrategyDecision`：

    * ``StrategyDecision.hold()`` —— 这一轮**不动**（持仓与现金保持不变）。
    * ``StrategyDecision.rebalance({...})`` —— 调到目标权重。
    * ``StrategyDecision.liquidate()`` —— **清仓**（全部换成现金）。

    旧的"直接返回权重字典"写法仍被接受一个版本（打 ``FutureWarning``）：
    非空按再平衡解释、空按清仓解释。**``None`` 不再接受** —— 它同时
    可能是"还没想好"和"忘了写 return"，引擎不替用户猜。

    约定
    ----
    * 调仓在**调仓日当日收盘价**成交（不含日内择时）。
    * 佣金 ``fee_bps`` + 滑点 ``slip_bps``，买入上浮、卖出下压。
    * 现金不足以完成全部买入时，按比例缩放买入金额。
    * 权重偏离目标 2% 以内不交易（减少无意义的换手与成本）。
    * ``cash_apy`` 是**闲置现金的年化利率**（默认 ``0.0``，即不计息）。

      这一项曾经被面板写成"按货币基金计息"，而引擎其实从未计息 ——
      界面在撒谎。默认保持 0 是为了**保守**（不给未实现的收益加分），
      但它必须是一个**显式参数**，并且在结果里如实披露实际赚到/亏了
      多少利息，不能由界面替用户假设。
    * ``calendar`` 是**完整交易日历**（见 :func:`month_ends`）。月末
      调仓日必须按日历算，否则"历史截断在哪里"会凭空改写已经发生
      的交易。调用方应当传**未截断**的交易日轴。
    * ``initial_state`` 是**起始账户状态**（Phase 5c）：给了它就用它
      的现金与持仓开仓（``start_cash`` 被忽略），并把这一轮结束时的
      状态放进返回值的 ``final_state``。这让"把历史切成几段、每段
      接着上一段继续"成为可能 —— 每一段的起始仓位是上一段**真的
      执行完**留下来的持仓，而不是"该参数在全部历史里的模拟结果"。
    * ``trade_window`` 是 ``(起, 止)``（含两端，日期字符串）：只有
      落在窗口里的日子才调仓、计息、记账。**策略仍然看到完整历史**
      （窗口之前的行情照样在视野里），所以需要回看窗口的策略不会
      因为窗口被截断而失去预热。

    返回 ``{"curve": [{"d":..., "eq":...}], "trades": [...],
    "interest_earned": ..., "cash_apy": ...,
    "decision_counts": {"hold": n, "rebalance": n, "liquidate": n},
    "final_state": AccountState}``。
    """
    fee = fee_bps / 1e4
    slip = slip_bps / 1e4
    # ---- 入口校验 ----
    # 零价会让净值曲线炸到 1e20；NaN 会被指标函数悄悄丢掉，于是 CAGR 报成
    # 1e15、最大回撤报成 0.0。这两种数字放在一起不可能同时为真 —— 与其
    # 让它流到报告里，不如在门口就说清楚是哪个标的、哪一天、什么值。
    validation.validate_matrix(mat, dates, where="backtest")
    if rebal_dates is None:
        rebal_dates = month_ends(dates, calendar)
    else:
        rebal_dates = set(rebal_dates)

    # ---- 起始账户（Phase 5c）----
    if initial_state is not None and not isinstance(initial_state, AccountState):
        raise ValidationError(
            "initial_state 必须是 AccountState（收到 {0}）".format(
                type(initial_state).__name__))
    w_start = w_end = None
    if trade_window is not None:
        w_start, w_end = trade_window
        if not (isinstance(w_start, str) and isinstance(w_end, str)):
            raise ValidationError(
                "trade_window 必须是 (起始日, 结束日) 两个日期字符串")
        if w_start > w_end:
            raise ValidationError(
                "trade_window 的起始日不能晚于结束日（{0} > {1}）".format(
                    w_start, w_end))

    if initial_state is not None:
        cash = float(initial_state.cash)
        pos: Dict[str, float] = dict(initial_state.positions)
        # 带着上一段留下的持仓进来，却没在行情矩阵里 —— 那会在调仓时
        # 变成一句莫名其妙的 KeyError。这里说清楚。
        missing = sorted(c for c in pos if c not in mat)
        if missing:
            raise ValidationError(
                "起始账户带着行情矩阵里没有的持仓：{0}".format(
                    "、".join(missing)))
    else:
        cash = float(start_cash)
        pos = {}                      # code -> 份额
    curve: List[Dict] = []
    trades: List[Dict] = []
    interest_earned = 0.0
    # 决策计数：这一轮回测里三种动作各出现了多少次（报告要如实披露）。
    decision_counts: Dict[str, int] = {
        DECISION_HOLD: 0, DECISION_REBALANCE: 0, DECISION_LIQUIDATE: 0,
    }
    n_decisions = 0
    # 现金按 (1+apy)^(1/244)-1 的日息复利，与 metrics 的 244 交易日/年一致
    daily_cash_rate = ((1.0 + cash_apy) ** (1.0 / TRADING_DAYS) - 1.0
                       if cash_apy > 0 else 0.0)

    for i, d in enumerate(dates):
        if w_start is not None and not (w_start <= d <= w_end):
            # 窗口之外：不调仓、不计息、不记账。但**行情照样在视野里**
            # —— 策略在窗口内被问到时，看到的仍是完整历史（预热不丢）。
            continue
        val = cash + sum(sh * (mat[c][i] or 0.0) for c, sh in pos.items())

        if d in rebal_dates:
            # 策略只拿到"截至今天"的视图：mat[c][j] 中 j > i 会抛
            # LookAheadError，把静默的未来函数变成响亮的错误。
            mview, dview = guard.guard_view(mat, dates, i)
            # **决定的契约**（Phase 5b）：策略必须说清楚这一轮要做什么 ——
            # 不动 / 调到目标权重 / 清仓。过去这里写的是
            # `weights_fn(...) or {}`：返回 None（"还没想好"）、返回 {}
            # （"清仓"）、忘了写 return，三件事被压成同一件，于是"忘了"
            # 也会被当成清仓，悄悄改掉回测数字。
            decision = to_decision(weights_fn(d, mview, dview, i),
                                   where="策略函数（{0} 的第 {1} 个调仓日）".format(
                                       d, n_decisions + 1))
            decision_counts[decision.action] = \
                decision_counts.get(decision.action, 0) + 1
            n_decisions += 1
            if decision.action == DECISION_HOLD:
                # 不动：持仓与现金原样保留（现金利息照算 —— 那不是交易）。
                pass
            else:
                if decision.action == DECISION_REBALANCE:
                    w = normalize_weights(decision.weights, mat, i)
                else:
                    # 清仓：目标权重为空。
                    w = {}
                # 注意：**空权重也要调仓**。清仓的意思是"全部换成现金"，
                # 早先的版本在这里 `if w:` 跳过了空权重，于是持仓永远卖不掉
                # —— 一个"全现金"策略实际上一分钱也没退出。
                cash = _rebalance(cash, pos, mat, dates, i, w, val, fee, slip,
                                  tolerance, trades)

        # 闲置现金计息（在调仓之后 —— 当日的钱已经花在头寸上了）
        if daily_cash_rate:
            interest = cash * daily_cash_rate
            cash += interest
            interest_earned += interest

        # 净值在调仓之后记录：成交价即当日收盘价，净值不受调仓影响，
        # 只体现交易成本。这一点很重要 —— 否则日收益序列会多出一笔
        # "凭空"的负收益。
        val = cash + sum(sh * (mat[c][i] or 0.0) for c, sh in pos.items())
        curve.append({"d": d, "eq": val})

    return {"curve": curve, "trades": trades,
            "interest_earned": interest_earned, "cash_apy": cash_apy,
            "decision_counts": decision_counts,
            # 结束时的账户（Phase 5c）：交给下一段接着走。
            "final_state": AccountState(cash=cash, positions=pos)}


def _rebalance(cash, pos, mat, dates, i, w, target_val, fee, slip,
               tolerance, trades):
    """在 ``i`` 日以收盘价调仓。

    ``pos`` 是可变 dict，传入后原地修改。
    ``cash`` 是 float，Python 按值传递 —— 因此**必须返回**新的现金余额，
    调用方要接住返回值。（这是本引擎历史上最隐蔽的一个 bug：
    忘记接收返回值会导致现金永远不扣减，权益虚增。）
    """
    # 1) 卖出超配
    for c in list(pos.keys()):
        pxv = mat[c][i]
        if pxv is None:
            continue
        cur = pos[c] * pxv
        tgt = target_val * w.get(c, 0.0)
        if cur <= tgt * (1.0 + tolerance):
            continue
        # 残余（目标权重）如果小到会成为"粉尘"（低于组合价值的 0.1%），
        # 就连同残余一起卖掉，折现回现金。
        #
        # 早先的版本是先卖到目标、然后 `if pos[c]*pxv < target_val*0.001:
        # del pos[c]` —— 残余持仓**凭空消失**：既不在持仓里，也不在现金里，
        # 净值凭空少了一块，资产守恒被破坏。
        if tgt < target_val * 0.001:
            sell_v = cur
        else:
            sell_v = cur - tgt
        sell_sh = sell_v / pxv
        cash += sell_sh * pxv * (1.0 - fee - slip)
        trades.append({
            "d": dates[i], "code": c, "name": NAME.get(c, c),
            "side": "sell", "px": pxv, "value": sell_v,
        })
        pos[c] -= sell_sh
        if pos[c] * pxv < target_val * 0.001:
            del pos[c]

    # 2) 买入低配（现金不足按比例缩放）
    buys = []
    for c, wt in w.items():
        pxv = mat[c][i]
        if pxv is None:
            continue
        cur = pos.get(c, 0.0) * pxv
        tgt = target_val * wt
        if tgt > cur * (1.0 + tolerance):
            buys.append((c, pxv, tgt - cur))
    need = sum(b[2] for b in buys)
    scale = 1.0 if need <= cash * 0.995 else (cash * 0.995 / need if need > 0 else 1.0)
    for c, pxv, amt in buys:
        amt *= scale
        if amt <= 0:
            continue
        shares = amt / (pxx_guard(pxv) * (1.0 + fee + slip))
        cost = shares * pxv * (1.0 + fee + slip)
        if cost > cash:
            continue
        cash -= cost
        pos[c] = pos.get(c, 0.0) + shares
        trades.append({
            "d": dates[i], "code": c, "name": NAME.get(c, c),
            "side": "buy", "px": pxv, "value": amt,
        })
    return cash


def pxx_guard(px: float) -> float:
    """最后一道防线：价格为 0 或负时**不允许成交**（会除零）。

    Phase 5a 之前，这里的 docstring 写着"不允许成交"，代码却把价格替换成
    `1e-12` **照常成交** —— 份额直接冲到 1e18 量级，净值被顶成 1e19。
    那不是崩溃，是**假结果**：曲线还在，指标还在，只是全错了。

    现在正常路径根本走不到这里：`backtest()` 的入口校验（`core.validation`）
    会先把非正价、NaN 拦下来并抛 `ValidationError`。这一层保留，是为了
    那些绕过入口直接调内部函数的路（以及将来新写的代码路径）——
    它的职责是"不许除零"，不是"造一个假价格"。
    """
    return px if px and px > 0 else 1e-12


def bench_from_mat(
    mat: Dict[str, List[Optional[float]]],
    code: str,
    dates: Sequence[str],
    cash0: float = 1_000_000.0,
) -> Dict:
    """单资产买入持有基准（含交易成本近似）。"""
    col = mat.get(code)
    if not col:
        return {}
    eq: List[Dict] = []
    base = None
    for i, d in enumerate(dates):
        if col[i] is None:
            continue
        if base is None:
            base = col[i]
        eq.append({"d": d, "eq": cash0 * col[i] / base})
    if not eq:
        return {}
    return summarize([c["eq"] for c in eq], [c["d"] for c in eq])


def run(
    weights_fn: WeightsFn,
    mat: Dict[str, List[Optional[float]]],
    dates: Sequence[str],
    **kw,
) -> Dict:
    """跑一次回测并直接返回指标字典。"""
    res = backtest(weights_fn, mat, dates, **kw)
    return summarize([c["eq"] for c in res["curve"]], [c["d"] for c in res["curve"]])


def yearly(curve: Sequence[Dict]) -> Dict[str, float]:
    """由 ``curve`` 计算年度收益率（兼容旧调用方式）。"""
    from .metrics import yearly_returns
    return yearly_returns([c["eq"] for c in curve], [c["d"] for c in curve])


def metrics_of(curve: Sequence[Dict], rf: float = 0.018) -> Dict:
    """由 ``curve`` 直接得到指标字典（兼容旧调用方式）。"""
    return summarize([c["eq"] for c in curve], [c["d"] for c in curve], rf=rf)


def fmt(m: Dict, label: str = "") -> str:
    """一行式指标摘要，便于 CLI 输出。"""
    if not m:
        return f"{label}: no data"
    return (
        f"{label:22} 总收益{m['total']*100:8.2f}%  年化{m['cagr']*100:6.2f}%  "
        f"波动{m['vol']*100:5.1f}%  夏普{m['sharpe']:5.2f}  Sortino{m['sortino']:5.2f}  "
        f"回撤{m['maxdd']*100:7.2f}%  Calmar{m['calmar']:5.2f}  胜率{m['win_rate']*100:4.1f}%"
    )
