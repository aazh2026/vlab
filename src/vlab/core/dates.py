# -*- coding: utf-8 -*-
"""日期工具 / Date helpers.

为什么单独一个模块
------------------
回测用**交易日**（244 天/年，见 ``metrics.TRADING_DAYS``），
财富用**自然日**（365 天/年）。两个口径混用会直接算错年化。

这里只放自然日相关的工具，并明确写出两者的差别，避免以后有人顺手复用。

双时间轴
--------
领域里的每条记录都有两个时间：

* ``valid_at``   —— 现实世界里这件事对应的时间点。
* ``recorded_at`` —— 系统获知它的时间。

历史分析因此有两种视图：**Actual**（只用 ``recorded_at <= 查询时点`` 的数据）
与 **Restated**（允许用后来补录的数据重算）。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional, Union

from .errors import ValidationError

__all__ = [
    "parse_date",
    "parse_timestamp",
    "format_date",
    "days_between",
    "add_years",
    "add_months",
    "year_fraction",
    "DAYS_PER_YEAR",
    "TRADING_DAYS_PER_YEAR",
]

#: 财富口径：自然日年化。
DAYS_PER_YEAR = 365

#: 回测口径：交易日年化（与 ``vlab.metrics.TRADING_DAYS`` 一致，仅作对照说明）。
TRADING_DAYS_PER_YEAR = 244

DateLike = Union[str, date, datetime]


def parse_date(value: DateLike) -> date:
    """把 ``"2026-11-27"`` / ``date`` / ``datetime`` 统一成 ``date``。

    导入 CSV 时常带时间戳（``2025-01-10T09:30:00``），取其**日期部分** ——
    ISO 8601 的日期部分是明确的，不算猜测。
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        for fmt in (
            "%Y-%m-%d",
            "%Y/%m/%d",
            "%Y%m%d",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%d %H:%M:%S",
        ):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        raise ValidationError(
            "无法解析日期：%r（应为 YYYY-MM-DD，可带时间戳后缀）" % value
        )
    raise ValidationError("无法解析日期：%r" % (value,))


def parse_timestamp(value: Optional[str]) -> Optional[datetime]:
    """解析 ISO 时间戳；``None``/空串返回 ``None``（"还没记录"是合法状态）。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        raise ValidationError("无法解析时间戳：%r" % value)


def format_date(value: Optional[date]) -> str:
    """统一输出 ``YYYY-MM-DD``。"""
    if value is None:
        return ""
    return value.strftime("%Y-%m-%d")


def days_between(start: date, end: date) -> int:
    """两个日期之间相差的自然日数（``end - start``）。"""
    return (end - start).days


def add_years(value: date, years: int) -> date:
    """加 N 年；2 月 29 日落到不闰年时退到 2 月 28 日。"""
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def add_months(value: date, months: int) -> date:
    """加 N 月（月末自动收敛到目标月的最后一天）。"""
    total = value.month - 1 + months
    year = value.year + total // 12
    month = total % 12 + 1
    if month == 12:
        nxt = date(year + 1, 1, 1)
    else:
        nxt = date(year, month + 1, 1)
    last = nxt - timedelta(days=1)
    return date(year, month, min(value.day, last.day))


def year_fraction(start: date, end: date) -> float:
    """按**自然日 365** 计算的年化小数（用于 CAGR）。

    与回测的 244 天口径**不可混用**。
    """
    days = days_between(start, end)
    if days <= 0:
        raise ValidationError("年化区间必须为正：%s → %s" % (start, end))
    return days / float(DAYS_PER_YEAR)
