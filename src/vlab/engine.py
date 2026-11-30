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

import math
import os
from typing import Callable, Dict, Iterable, List, Optional, Sequence

from . import guard
from .metrics import summarize, TRADING_DAYS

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

WeightsFn = Callable[..., Dict[str, float]]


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
# 汇率（USD -> CNY）
# --------------------------------------------------------------------------
#: 需要做汇率换算的资产前缀（价格以美元计价）
FX_PREFIXES = ("us",)


def load_fx_meta(data_dir: str) -> Dict:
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

    path = _os.path.join(data_dir, "fx_usdcny_meta.json")
    if not _os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            meta = _json.load(f)
    except Exception:
        return {}
    return meta if isinstance(meta, dict) else {}


def load_fx(data_dir: str) -> Dict[str, float]:
    """读取缓存的 USDCNY 汇率，返回 ``{date: rate}``。

    汇率缺失时返回空 dict —— 引擎会退化成"不做换算"，
    但这个退化**必须被披露**，不能静默（见 ``fx_missing``）。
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
IMPOSSIBLE_MOVE = 0.5


def _sanitize_rows(rows: List[dict]) -> List[dict]:
    """丢掉两类不可信的历史（脏数据防线）。

    1. **非正价格**：前复权序列在极端分红/拆分历史上会算出负价格；负价一旦
       进入回测，净值曲线会失真到无法解释。
    2. **不可能的单日跳变**：一天涨跌超过 ±65% 的日子是复权伪影，它之前的
       整段历史（以及它当天）都不可信。

    处理方式都是「丢掉前面那一整段」，而不是就地填前值 —— 填前值等于凭空
    造出一段"没涨没跌"的行情，那是本项目最讨厌的那种谎话。缺口要么由指数
    代理补齐（见 ``vlab.proxy``），要么就诚实地空着。
    """
    if not rows:
        return rows
    cut = 0
    for i, r in enumerate(rows):
        c = r.get("c")
        if "c" in r and (not isinstance(c, (int, float)) or isinstance(c, bool)
                         or c <= 0):
            cut = max(cut, i + 1)
    prev = None
    for i, r in enumerate(rows):
        c = r.get("c")
        if not isinstance(c, (int, float)) or isinstance(c, bool) or c <= 0:
            prev = None
            continue
        if prev is not None and abs(math.log(c / prev)) > IMPOSSIBLE_MOVE:
            cut = max(cut, i + 1)
            # 跳变日之后的那一点不能再拿这个坏点做比较，否则会连锁误判。
            prev = None
            continue
        prev = c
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
                use_fx: bool = True, use_proxy: bool = True) -> Dict[str, List[tuple]]:
    """读取本地缓存行情并加工成 ``{code: [(date, close), ...]}``。

    缺货/未上市资产会被自动跳过；调用方需自行确认资产实际可用区间。

    ``use_fx``
        是否把美元计价的资产换算成人民币（用缓存的 USDCNY 汇率）。
        关闭或缺少汇率缓存时**退化为不换算** —— 这是已知偏差，
        详见 README 的"已知局限"。

    ``use_proxy``
        是否给上市较晚的 ETF 接上"同一口径"的代理历史（见 ``vlab.proxy``）。
        只有通过漂移/接缝检验的映射才会被启用，其余标的**保持现金缺口**，
        由报告如实披露。关闭后所有资产都从各自上市日才开始有价。
    """
    import json
    import os

    if data_dir is None:
        data_dir = default_data_dir()
    codes = list(codes or [c for c, *_ in UNIVERSE])
    out: Dict[str, List[tuple]] = {}
    fx = load_fx(data_dir) if use_fx else {}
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

    # ---- 汇率换算：美元价 → 人民币价 ----
    if fx:
        for c in list(out.keys()):
            if not c.startswith(FX_PREFIXES):
                continue
            col = _fx_series([d for d, _ in out[c]], fx)
            conv = []
            for (d, px), rate in zip(out[c], col):
                conv.append((d, px * rate) if rate else (d, px))
            out[c] = conv

    # ---- 先对账，再代理 ----
    # 坏行情（与跟踪指数对不上账的前复权段）无论是否启用代理都要裁掉 ——
    # 数据不真的东西，多准的代理也救不回来。裁掉的缺口由代理接上（如果
    # 代理被接受），否则就诚实地空着。
    from . import proxy as PROXY

    px_series, _info = PROXY.prepare(data_dir, fx)
    out = PROXY.trim_untrusted(out, _info)
    if use_proxy and px_series:
        out = PROXY.stitch(out, px_series)
    return out


def proxy_facts(data_dir: Optional[str] = None, use_fx: bool = True) -> Dict:
    """指数代理机制的判定结果（采纳 / 拒绝 + 实测漂移），供报告披露。"""
    from . import proxy as PROXY

    if data_dir is None:
        data_dir = default_data_dir()
    fx = load_fx(data_dir) if use_fx else {}
    return PROXY.facts(data_dir, fx)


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
    """返回一个恒定权重的策略函数。"""

    def fn(d, mat, dates, i):
        return dict(weights)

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
) -> Dict:
    """执行一次带回测。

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

    返回 ``{"curve": [{"d":..., "eq":...}], "trades": [...],
    "interest_earned": ..., "cash_apy": ...}``。
    """
    fee = fee_bps / 1e4
    slip = slip_bps / 1e4
    if rebal_dates is None:
        rebal_dates = month_ends(dates, calendar)
    else:
        rebal_dates = set(rebal_dates)

    cash = float(start_cash)
    pos: Dict[str, float] = {}      # code -> 份额
    curve: List[Dict] = []
    trades: List[Dict] = []
    interest_earned = 0.0
    # 现金按 (1+apy)^(1/244)-1 的日息复利，与 metrics 的 244 交易日/年一致
    daily_cash_rate = ((1.0 + cash_apy) ** (1.0 / TRADING_DAYS) - 1.0
                       if cash_apy > 0 else 0.0)

    for i, d in enumerate(dates):
        val = cash + sum(sh * (mat[c][i] or 0.0) for c, sh in pos.items())

        if d in rebal_dates:
            # 策略只拿到"截至今天"的视图：mat[c][j] 中 j > i 会抛
            # LookAheadError，把静默的未来函数变成响亮的错误。
            mview, dview = guard.guard_view(mat, dates, i)
            w = normalize_weights(weights_fn(d, mview, dview, i) or {}, mat, i)
            # 注意：**空权重也要调仓**。策略返回 {} 的意思是"清仓持币"，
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
            "interest_earned": interest_earned, "cash_apy": cash_apy}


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
    """防御性：价格为 0 或负时不允许成交（会除零）。"""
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
