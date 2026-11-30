# -*- coding: utf-8 -*-
"""领域层共用异常 / Shared domain errors.

为什么要自己定义一套异常
----------------------
账本和回测是两套语义。回测里"某个标的价格缺失"退化成现金是可以接受的降级；
账本里"缺少估值"必须**显式缺失**，不能悄悄变成 0。

所以这里刻意不给"降级"留后门：领域层抛异常，上层决定是标记缺失还是致命错误。
"""
from __future__ import annotations


class VlabError(Exception):
    """vlab 领域层异常基类。"""


class ValidationError(VlabError):
    """字段不合法（类型、取值范围、枚举值等）。"""


class CurrencyMismatchError(VlabError):
    """试图做跨币种运算。

    账本里所有金额都带币种。USD 与 CNY 相加没有默认汇率可用 ——
    静默按某个汇率相加，会在系统里埋下一个"数字看起来对、实际错了"的地方。
    """


class MissingDataError(VlabError):
    """需要的数据不存在。

    注意：这不是"用 0 代替"的许可。调用方应该把它转成"未完成估值"的显式状态。
    """


class DuplicateRecordError(VlabError):
    """记录重复，且不允许重复（导入去重、幂等键冲突等）。"""


class ImportValidationError(VlabError):
    """导入行校验失败（类型、日期、重复、枚举等）。"""


class ImmutabilityError(VlabError):
    """试图修改不可变对象，或对已过账记录做物理修改。

    账本的历史是事实。交易错了用冲正，不改原记录。
    """
