# -*- coding: utf-8 -*-
"""引擎入口校验 / Check the inputs before the engine starts computing.

为什么要单独一层
--------------
回测的输入一旦坏了，**错误不会停在入口**：

* 零价会让净值曲线炸到 ``1.09e+20``，看起来"有数字"，其实全是垃圾；
* NaN 会被指标函数悄悄丢掉，于是 CAGR 报成 ``1.21e+15``、最大回撤报成
  ``0.0`` —— 这两个数放在一起**不可能同时为真**，但没人会发现。

这类错误最坏的地方不是崩，而是**不崩**：给出一份看着能用的假报告。
所以规矩是：**入口就抛** :class:`vlab.core.errors.ValidationError`，
并且说清楚是哪个标的、哪一天、什么值。

两类问题要分清
--------------
* **能被裁掉的**：前复权伪影造成的脏前缀（非正价、NaN、单日跳变）。
  引擎的读入口已经会裁掉它们（见 :func:`vlab.core.quality.untrusted_cut`），
  这不是错误，只是必须**说出来**（这一刀砍掉了多少天）。
* **会让引擎出错的**：日期重复或逆序、日期格式不对、行结构不对、
  序列长度对不上。这些**裁不掉**，只能报错。

所以本模块给两种问法：

* :func:`check_rows` / :func:`check_series` / :func:`check_matrix` —— 返回问题清单，
  体检用（``vlab doctor``）；
* :func:`validate_rows` / :func:`validate_series` / :func:`validate_matrix` ——
  直接抛异常，入口用。

**"体检"和"入口"用的是同一套判定** —— 体检说"这里坏了"，入口就真的会拒绝，
不会出现"体检说没问题，跑起来炸了"这种事。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .dates import parse_date
from .errors import ValidationError
from .quality import IMPOSSIBLE_MOVE, has_valid_price

__all__ = [
    "Issue",
    "KIND_BAD_DATE",
    "KIND_BAD_ROW",
    "KIND_DUPLICATE_DATE",
    "KIND_IMPOSSIBLE_MOVE",
    "KIND_LENGTH_MISMATCH",
    "KIND_NON_POSITIVE",
    "KIND_NOT_A_NUMBER",
    "KIND_OUT_OF_ORDER",
    "HANDLED_KINDS",
    "BLOCKING_KINDS",
    "check_matrix",
    "check_rows",
    "check_series",
    "validate_matrix",
    "validate_rows",
    "validate_series",
]

KIND_BAD_DATE = "bad_date"
KIND_BAD_ROW = "bad_row"
KIND_DUPLICATE_DATE = "duplicate_date"
KIND_IMPOSSIBLE_MOVE = "impossible_move"
KIND_LENGTH_MISMATCH = "length_mismatch"
KIND_NON_POSITIVE = "non_positive"
KIND_NOT_A_NUMBER = "not_a_number"
KIND_OUT_OF_ORDER = "out_of_order"

#: 引擎读入口能裁掉的那一类（前缀一裁，问题随之消失 —— 但要说出来）
HANDLED_KINDS = frozenset(
    {KIND_NON_POSITIVE, KIND_NOT_A_NUMBER, KIND_IMPOSSIBLE_MOVE}
)

#: 裁不掉的那一类：只能报错
BLOCKING_KINDS = frozenset(
    {
        KIND_BAD_DATE,
        KIND_BAD_ROW,
        KIND_DUPLICATE_DATE,
        KIND_LENGTH_MISMATCH,
        KIND_OUT_OF_ORDER,
    }
)

_MAX_LISTED = 8


@dataclass(frozen=True)
class Issue:
    """一处数据问题。

    ``kind`` 是机器读的口径（见 ``KIND_*``），``detail`` 是给人看的一句话。
    """

    kind: str
    asset: str
    date: Optional[str] = None
    value: Optional[str] = None
    detail: str = ""

    @property
    def blocking(self) -> bool:
        """这条问题能不能靠"裁掉前面那段"解决。"""
        return self.kind in BLOCKING_KINDS

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "asset": self.asset,
            "date": self.date,
            "value": self.value,
            "detail": self.detail,
            "blocking": self.blocking,
        }


def _describe(value: Any) -> str:
    """把一个值说清楚（给日志看，不给程序看）。"""
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return repr(value)
    if isinstance(value, str):
        return value[:40]
    return repr(value)


def _check_dates(
    dates: Sequence[Any], asset: str, issues: List[Issue]
) -> None:
    """日期轴体检：格式、重复、逆序。

    比对用的是**解析出来的日期**，不是原始字符串 —— "2024/01/01" 与
    "2024-01-01" 是同一天（重复），而拿字符串比大小会把它们的先后
    关系判反。
    """
    seen = set()
    prev: Optional[Any] = None
    prev_text: Optional[str] = None
    for raw in dates:
        if raw is None or raw == "":
            issues.append(
                Issue(KIND_BAD_DATE, asset, None, _describe(raw), "日期为空")
            )
            continue
        try:
            parsed = parse_date(raw)
        except Exception:
            issues.append(
                Issue(
                    KIND_BAD_DATE,
                    asset,
                    str(raw),
                    _describe(raw),
                    "日期不是 YYYY-MM-DD",
                )
            )
            continue
        if parsed in seen:
            issues.append(
                Issue(
                    KIND_DUPLICATE_DATE,
                    asset,
                    str(raw),
                    None,
                    "同一天出现了两次",
                )
            )
        seen.add(parsed)
        if prev is not None and parsed < prev:
            issues.append(
                Issue(
                    KIND_OUT_OF_ORDER,
                    asset,
                    str(raw),
                    None,
                    "日期逆序：{0} 出现在 {1} 之后".format(raw, prev_text),
                )
            )
        prev = parsed
        prev_text = str(raw)


def _check_price(
    price: Any, asset: str, date: Optional[str], issues: List[Issue]
) -> bool:
    """价格体检。返回 True 表示这个价格可以用。"""
    if isinstance(price, bool) or not isinstance(price, (int, float)):
        issues.append(
            Issue(
                KIND_NOT_A_NUMBER,
                asset,
                date,
                _describe(price),
                "价格不是数字",
            )
        )
        return False
    if math.isnan(price) or math.isinf(price):
        issues.append(
            Issue(
                KIND_NOT_A_NUMBER,
                asset,
                date,
                _describe(price),
                "价格不是有限数",
            )
        )
        return False
    if price <= 0:
        issues.append(
            Issue(
                KIND_NON_POSITIVE,
                asset,
                date,
                _describe(price),
                "价格必须大于 0",
            )
        )
        return False
    return True


def check_rows(
    rows: Sequence[Mapping[str, Any]], asset: str = ""
) -> List[Issue]:
    """体检一批**原始缓存行**（``{"d": 日期, "c": 价格}``）。

    判定口径与引擎读入口一致（见 :func:`vlab.core.quality.untrusted_cut`）：
    非正价与不可能的单日跳变是**能被裁掉的**（前缀一裁，问题随之消失）；
    日期重复 / 逆序 / 格式不对是**裁不掉的**。
    """
    issues: List[Issue] = []
    dates: List[str] = []
    prices: List[Optional[float]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping) or not row.get("d"):
            issues.append(
                Issue(
                    KIND_BAD_ROW,
                    asset,
                    None,
                    None,
                    "第 {0} 行不是一条完整的行情行".format(index + 1),
                )
            )
            continue
        raw_date = row.get("d")
        dates.append(str(raw_date))
        price = row.get("c")
        if _check_price(price, asset, str(raw_date), issues):
            prices.append(float(price))
        else:
            prices.append(None)

    _check_dates(dates, asset, issues)

    prev: Optional[float] = None
    for index, price in enumerate(prices):
        if price is None:
            prev = None
            continue
        if prev is not None and abs(math.log(price / prev)) > IMPOSSIBLE_MOVE:
            issues.append(
                Issue(
                    KIND_IMPOSSIBLE_MOVE,
                    asset,
                    dates[index] if index < len(dates) else None,
                    _describe(price),
                    "单日涨跌超过 ±65%：复权伪影",
                )
            )
            prev = None
            continue
        prev = price
    return issues


def check_series(
    series: Mapping[str, Sequence[Tuple[Any, Any]]]
) -> List[Issue]:
    """体检引擎序列（``{code: [(日期, 价格), ...]}``）。

    每个标的单独体检；不同标的**长度可以不一样**（那是"这个标的上市晚"，
    不是错误），只有日期本身出问题才算问题。
    """
    issues: List[Issue] = []
    for asset in sorted(series):
        rows = list(series[asset] or [])
        dates = []
        prices = []
        for item in rows:
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                issues.append(
                    Issue(
                        KIND_BAD_ROW,
                        asset,
                        None,
                        _describe(item),
                        "序列元素不是 (日期, 价格)",
                    )
                )
                dates.append("")
                prices.append(None)
                continue
            dates.append(item[0])
            prices.append(item[1])
        _check_dates(dates, asset, issues)
        for date, price in zip(dates, prices):
            _check_price(price, asset, None if date == "" else str(date), issues)
    return issues


def check_matrix(
    mat: Mapping[str, Sequence[Optional[float]]],
    dates: Sequence[str],
) -> List[Issue]:
    """体检对齐后的矩阵（``{code: [价格或 None, ...]}``）。

    ``None`` 表示"那天没有报价"，是**合法**的（上市前、停牌）；
    长度对不上、出现 NaN 或非正价，才是问题。
    """
    issues: List[Issue] = []
    n = len(dates)
    for asset in sorted(mat):
        column = list(mat[asset] or [])
        if len(column) != n:
            issues.append(
                Issue(
                    KIND_LENGTH_MISMATCH,
                    asset,
                    None,
                    "{0} 列对 {1} 个日期".format(len(column), n),
                    "矩阵列长与日期轴不一致",
                )
            )
        for index, value in enumerate(column):
            if value is None:
                continue
            date = dates[index] if index < len(dates) else None
            _check_price(value, asset, date, issues)
    return issues


def _format(issues: Sequence[Issue], where: str) -> str:
    head = "输入校验失败" if not where else "输入校验失败（{0}）".format(where)
    lines = [head]
    for issue in list(issues)[:_MAX_LISTED]:
        lines.append(
            "  - [{0}] {1} {2}：{3}（值：{4}）".format(
                issue.kind,
                issue.asset,
                issue.date or "",
                issue.detail,
                issue.value if issue.value is not None else "-",
            )
        )
    if len(issues) > _MAX_LISTED:
        lines.append("  - …还有 {0} 处".format(len(issues) - _MAX_LISTED))
    return "\n".join(lines)


def validate_rows(
    rows: Sequence[Mapping[str, Any]], asset: str = "", where: str = ""
) -> None:
    """体检原始缓存行；发现**裁不掉**的问题就抛异常。"""
    issues = check_rows(rows, asset)
    blocking = [i for i in issues if i.blocking]
    if blocking:
        raise ValidationError(_format(blocking, where))


def validate_series(
    series: Mapping[str, Sequence[Tuple[Any, Any]]], where: str = ""
) -> None:
    """体检引擎序列；有**任何**问题就抛异常。

    序列里的脏价在引擎读入口已经被裁掉了；走到这里还剩下脏价，
    说明**绕过了裁剪**把坏数据直接递了进来 —— 这种情况必须炸。
    """
    issues = check_series(series)
    if issues:
        raise ValidationError(_format(issues, where))


def validate_matrix(
    mat: Mapping[str, Sequence[Optional[float]]],
    dates: Sequence[str],
    where: str = "",
) -> None:
    """体检对齐后的矩阵；有**任何**问题就抛异常。

    ``None``（那天没有报价）是合法的；NaN、非正价、长度对不上都不合法。
    """
    issues = check_matrix(mat, dates)
    if issues:
        raise ValidationError(_format(issues, where))
