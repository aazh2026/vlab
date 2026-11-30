# -*- coding: utf-8 -*-
"""行情质量：哪些行能信，哪些行要打标隔离。

为什么"打标"而不是"删掉"
------------------------
以前发现一段脏历史，处理办法是**把整段裁掉**（``engine._sanitize_rows``
返回 ``rows[cut:]``）。裁掉的那段就此消失：磁盘上没了，报告里只剩一个
"丢了 N 天"的数字，没人知道那 N 天本来是什么。

现在改成**打标隔离**：

* 每一行都留下，带一个 ``quality_status``；
* 不可信的那一段标 ``QUARANTINED``（隔离，不参与计算，**但还在**）；
* 跳变那一天标 ``SUSPECT``（数值可疑，等人工确认）；
* 干净的标 ``OK``。

**引擎的读入口照旧裁掉不可信段** —— 回测行为一个字都不变，变的是
"这些数据还在，只是不参与计算"这件事**说得出来、查得到**。

口径只有一份
------------
"什么叫不可信"这条规则**只在这里实现一次**：

* :func:`untrusted_cut` —— 引擎读入口（``engine._sanitize_rows``）转调它；
* :func:`assess_rows` —— 落地层（``infrastructure/market_data``）转调它。

两处口径不会漂移 —— 这比"两边各写一遍、靠测试盯着"更可靠。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

from .provenance import QUALITY_OK, QUALITY_QUARANTINED, QUALITY_SUSPECT

__all__ = [
    "IMPOSSIBLE_MOVE",
    "REASON_NO_PRICE",
    "REASON_IMPOSSIBLE_MOVE",
    "REASON_UNTRUSTED_PREFIX",
    "REASON_LABELS_ZH",
    "RowQuality",
    "QualityReport",
    "untrusted_cut",
    "usable_rows",
    "assess_rows",
    "price_to_decimal",
    "has_valid_price",
]

#: 单日涨跌幅超过这个比例（对数收益）就不可能是正常行情 —— 成熟的 ETF 与指数
#: 不会一天涨跌 65%。这种日子一定是复权/拆分留下的伪影，它之前的整段历史
#: 都失去了可比性：按 10:1 拆分调整过的价格会把拆分当天变成 -90% 的假崩盘。
IMPOSSIBLE_MOVE = 0.5

#: 这一行根本没有价格（非正数 / 不是数字 / 缺字段）—— 它**存不成一条报价**。
REASON_NO_PRICE = "no_price"
#: 单日跳变超过阈值 —— 这天本身可疑（标 ``SUSPECT``）。
REASON_IMPOSSIBLE_MOVE = "impossible_move"
#: 落在不可信前缀里 —— 本身没毛病，但跟着一段不可信的历史一起被隔离。
REASON_UNTRUSTED_PREFIX = "untrusted_prefix"

REASON_LABELS_ZH = {
    REASON_NO_PRICE: "没有价格（非正价或缺值）",
    REASON_IMPOSSIBLE_MOVE: "单日跳变超过 ±65%，是复权伪影",
    REASON_UNTRUSTED_PREFIX: "落在不可信前缀里",
}

#: 行情价格保留的小数位。来源给的是 float，直接存会把二进制噪声
#: （``3.9260000000000002``）写进库里 —— 那是噪音，不是精度。
PRICE_PLACES = 8


def price_to_decimal(value) -> Optional[Decimal]:
    """把一个行情价转成 :class:`~decimal.Decimal`。

    * **不是数字 / 缺值 / 非正数** → 返回 ``None``（"没有价格"，
      不是 0，也不是 1）。
    * 是数字 → 转成 Decimal 并去掉 float 噪声。
    """
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float, Decimal)):
        return None
    try:
        price = Decimal(str(value))
    except Exception:  # pragma: no cover - Decimal(str(x)) 极少失败
        return None
    if not price.is_finite() or price <= 0:
        return None
    return price.quantize(Decimal(1).scaleb(-PRICE_PLACES))


def _valid_price(value) -> bool:
    """这一行的收盘价能不能当价格用。

    口径与引擎原来的判断**逐字一致**（``isinstance(c, (int, float))``
    且不是 bool 且大于 0）—— 连 ``Decimal`` 都不算"有效价格"，
    因为历史缓存里全是 JSON 解析出来的 float。
    """
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value > 0
    )


def has_valid_price(value) -> bool:
    """这个值能不能当价格用（公开口径，别的模块别去碰私有的那个）。

    与引擎读入口的判断**逐字一致** —— 谁来判断一行能不能用，
    只有这一个地方说了算。
    """
    return _valid_price(value)


def untrusted_cut(rows: Sequence[dict]) -> int:
    """不可信前缀有多长 —— 也就是"从第几行开始才干净"。

    判定两类问题：

    1. **非正价格**：前复权序列在极端分红/拆分历史上会算出负价格；负价一旦
       进入回测，净值曲线会失真到无法解释。
    2. **不可能的单日跳变**：一天涨跌超过 ±65% 的日子是复权伪影，它之前的
       整段历史（以及它当天）都不可信。

    处理方式都是"前面那一整段不可信"，而不是就地填前值 —— 填前值等于
    凭空造出一段"没涨没跌"的行情，那是本项目最讨厌的那种谎话。

    返回值是**行号**（0 表示整段都干净）；``rows[cut:]`` 就是可用的部分。
    """
    if not rows:
        return 0
    cut = 0
    for i, r in enumerate(rows):
        c = r.get("c")
        if "c" in r and not _valid_price(c):
            cut = max(cut, i + 1)
    prev = None
    for i, r in enumerate(rows):
        c = r.get("c")
        if not _valid_price(c):
            prev = None
            continue
        if prev is not None and abs(math.log(c / prev)) > IMPOSSIBLE_MOVE:
            cut = max(cut, i + 1)
            # 跳变日之后的那一点不能再拿这个坏点做比较，否则会连锁误判。
            prev = None
            continue
        prev = c
    return cut


def usable_rows(rows: Sequence[dict]) -> List[dict]:
    """可用的那一段（引擎读入口用的就是这个）。"""
    cut = untrusted_cut(rows)
    return list(rows[cut:]) if cut else list(rows)


@dataclass(frozen=True)
class RowQuality:
    """一行的质量判定。"""

    index: int
    date: str
    price: Optional[Decimal]
    quality_status: str
    reason: Optional[str] = None

    @property
    def is_usable(self) -> bool:
        return self.quality_status == QUALITY_OK

    @property
    def has_price(self) -> bool:
        return self.price is not None


@dataclass(frozen=True)
class QualityReport:
    """一段行情的质量体检报告。

    这些数字是**给人看的** —— 落地层、报告页、CLI 都要拿它说清
    "这一批数据里有多少能信、多少被隔离了、为什么"。
    """

    total: int = 0
    ok: int = 0
    suspect: int = 0
    quarantined: int = 0
    no_price: int = 0
    first: Optional[str] = None
    last: Optional[str] = None
    clean_first: Optional[str] = None
    clean_last: Optional[str] = None
    reasons: Dict[str, int] = field(default_factory=dict)

    @property
    def clean_count(self) -> int:
        """能进计算的行数。

        ``SUSPECT`` 不算 —— 跳变日本身落在被隔离的前缀里，引擎不会用它。
        """
        return self.ok

    def to_dict(self) -> Dict:
        return {
            "total": self.total,
            "ok": self.ok,
            "suspect": self.suspect,
            "quarantined": self.quarantined,
            "no_price": self.no_price,
            "first": self.first,
            "last": self.last,
            "clean_first": self.clean_first,
            "clean_last": self.clean_last,
            "reasons": dict(self.reasons),
        }

    def summary_zh(self) -> str:
        """一句话说清这批数据的成色。"""
        if not self.total:
            return "没有数据"
        head = ("%d 行：可用 %d，可疑 %d，已隔离 %d（其中 %d 行没有价格）"
                % (self.total, self.ok, self.suspect, self.quarantined,
                   self.no_price))
        if self.clean_first:
            head += "；可用区间 %s → %s" % (self.clean_first, self.clean_last)
        else:
            head += "；没有一段是干净的"
        return head


def assess_rows(rows: Sequence[dict]) -> Tuple[List[RowQuality], QualityReport]:
    """给每一行打质量标签，并汇总成报告。

    判定顺序
    --------
    1. 这一行没有价格（非正数 / 不是数字 / 缺 ``c``）→ ``QUARANTINED``，
       原因 ``no_price``。**它存不成一条报价**（领域模型拒绝非正价，
       数据库也 CHECK ``price > 0``），所以它只活在报告里。
    2. 这一行是跳变日 → ``SUSPECT``，原因 ``impossible_move``。
    3. 这一行落在不可信前缀里 → ``QUARANTINED``，原因 ``untrusted_prefix``。
    4. 其余 → ``OK``。

    "不可信前缀"的长度由 :func:`untrusted_cut` 给出 —— 与引擎读入口
    **同一口径**：报告里说"可用区间从 X 开始"，回测里就真的是从 X 开始。

    一处**已知**的细微差别：``±inf`` 在引擎的旧判断里算"有效价格"
    （``inf > 0``），这里算"没有价格"（非有限数存不进库）。差异只出现在
    非有限浮点上，而**引擎入口对 NaN/Inf 的校验是第 5 阶段的事** ——
    那时这个差别会一起消失。
    """
    rows = list(rows or [])
    cut = untrusted_cut(rows)

    # 先找出跳变日：引擎判定跳变时会把 prev 清掉，所以这里照抄同样的走法。
    jump_days = set()
    prev = None
    for i, r in enumerate(rows):
        c = r.get("c")
        if not _valid_price(c):
            prev = None
            continue
        if prev is not None and abs(math.log(c / prev)) > IMPOSSIBLE_MOVE:
            jump_days.add(i)
            prev = None
            continue
        prev = c

    tags: List[RowQuality] = []
    reasons: Dict[str, int] = {}
    counts = {"ok": 0, "suspect": 0, "quarantined": 0, "no_price": 0}
    for i, r in enumerate(rows):
        date = str(r.get("d") or "")
        price = price_to_decimal(r.get("c"))
        if price is None:
            status = QUALITY_QUARANTINED
            reason = REASON_NO_PRICE
        elif i in jump_days:
            status = QUALITY_SUSPECT
            reason = REASON_IMPOSSIBLE_MOVE
        elif i < cut:
            status = QUALITY_QUARANTINED
            reason = REASON_UNTRUSTED_PREFIX
        else:
            status = QUALITY_OK
            reason = None
        if status == QUALITY_OK:
            counts["ok"] += 1
        elif status == QUALITY_SUSPECT:
            counts["suspect"] += 1
        else:
            counts["quarantined"] += 1
            if reason == REASON_NO_PRICE:
                counts["no_price"] += 1
        if reason:
            reasons[reason] = reasons.get(reason, 0) + 1
        tags.append(
            RowQuality(
                index=i,
                date=date,
                price=price,
                quality_status=status,
                reason=reason,
            )
        )

    clean = [t for t in tags if t.quality_status == QUALITY_OK]
    report = QualityReport(
        total=len(rows),
        ok=counts["ok"],
        suspect=counts["suspect"],
        quarantined=counts["quarantined"],
        no_price=counts["no_price"],
        first=str(rows[0].get("d")) if rows else None,
        last=str(rows[-1].get("d")) if rows else None,
        clean_first=clean[0].date if clean else None,
        clean_last=clean[-1].date if clean else None,
        reasons=reasons,
    )
    return tags, report
