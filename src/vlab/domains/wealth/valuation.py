# -*- coding: utf-8 -*-
"""确定性净资产计算引擎 / Deterministic net-worth engine.

**纯函数**：不碰数据库、不碰网络、不看时钟、不读环境变量。
同样的输入 → **逐字节**相同的输出。

输入是什么
----------
一次"算清楚了"的账本状态：现金、资产（数量 + 采用的估值）、负债（余额），
以及那天查得到的汇率。输出是一张资产负债表。

四条口径
--------
1. **净资产 = Σ资产 − Σ负债**，逐项带币种换算记录（汇率、汇率日期、来源）。
2. **缺失不填零**。缺估值或缺汇率的项进 ``unvalued`` 清单 —— 读者看得见
   "少了什么"，而不是只看到"总额少了一项"。
3. **房产与房贷不得重复计入**。资产金额必须**声明**自己是毛值还是净值；
   "净值" + 同时扣这笔负债 = 扣了两遍 → 引擎直接报错。
4. **历史计算不得用当前价格回填历史**。引擎只看输入里给的估值，
   自己不去找"更新的"那一条 —— 选哪一条是调用方的决定
   （见 :mod:`vlab.domains.wealth.timeline` 的两种历史视图）。

为什么放在 ``domains/``
----------------------
它是**账本口径**，不是 IO：既不读库也不写库。调用方（``application/``）
负责把库里的东西拼成 :class:`ValuationInput`，再把结果写成快照。
这样"口径"本身可以被单独测 —— Golden Test 不需要数据库。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

from ...core.currency import normalize_currency
from ...core.errors import ValidationError
from .models import (
    AssetLine,
    BalanceSheet,
    LiabilityLine,
    REASON_MISSING_FX,
    REASON_NO_VALUATION,
    UnvaluedItem,
)

__all__ = [
    "CALCULATION_VERSION",
    "AMOUNT_BASIS_GROSS",
    "AMOUNT_BASIS_NET",
    "AssetPosition",
    "LiabilityBalance",
    "CashBalance",
    "ValuationInput",
    "compute_balance_sheet",
]

#: 计算口径版本。口径变了（怎么折算、怎么算重复计入）就升版本 ——
#: 旧快照带着旧版本号，复算时能看出"这个结论是用哪套口径算的"。
CALCULATION_VERSION = "wealth-1"

#: 资产金额是**毛值**：负债另行扣减。
AMOUNT_BASIS_GROSS = "gross"
#: 资产金额已经是**净值**（已经扣过它对应的负债）：负债端就不要再扣。
AMOUNT_BASIS_NET = "net"
_AMOUNT_BASES = (AMOUNT_BASIS_GROSS, AMOUNT_BASIS_NET)

_ZERO = Decimal(0)


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("%s 不能为空" % field)
    return value.strip()


def _to_decimal(value, field: str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValidationError("%s 不是数字：%r" % (field, value))
    try:
        return Decimal(str(value))
    except Exception:
        raise ValidationError("%s 不是数字：%r" % (field, value))


@dataclass(frozen=True)
class AssetPosition:
    """一项资产在某时点的位置。

    ``amount`` 是这一份资产的**金额**（不是单价）；``quantity`` 是数量
    （只有它和单价相乘才等于 ``amount`` —— 两者都留着，是为了"价格 × 数量
    = 金额"这件事能被核对）。
    """

    asset_id: str
    name: str
    currency: str
    amount: Optional[Decimal] = None
    quantity: Optional[Decimal] = None
    amount_basis: str = AMOUNT_BASIS_GROSS
    ownership_ratio: Decimal = Decimal(1)
    linked_liability_id: Optional[str] = None
    valuation_id: Optional[str] = None
    method: Optional[str] = None
    quality_status: Optional[str] = None
    account_id: Optional[str] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "asset_id", _require_text(self.asset_id, "asset_id"))
        object.__setattr__(self, "name", _require_text(self.name, "资产名"))
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        if self.amount is not None:
            object.__setattr__(self, "amount", _to_decimal(self.amount, "amount"))
        if self.quantity is not None:
            object.__setattr__(self, "quantity", _to_decimal(self.quantity, "quantity"))
        object.__setattr__(
            self, "ownership_ratio", _to_decimal(self.ownership_ratio, "ownership_ratio")
        )
        if self.ownership_ratio <= 0:
            raise ValidationError("持有比例必须为正：%r" % self.ownership_ratio)
        if self.amount_basis not in _AMOUNT_BASES:
            raise ValidationError(
                "未知的金额口径：%r（可选 %s）" % (self.amount_basis, ", ".join(_AMOUNT_BASES))
            )


@dataclass(frozen=True)
class LiabilityBalance:
    """一笔负债在某时点的余额。"""

    liability_id: str
    name: str
    currency: str
    amount: Decimal
    ownership_ratio: Decimal = Decimal(1)
    account_id: Optional[str] = None
    source: Optional[str] = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "liability_id", _require_text(self.liability_id, "liability_id")
        )
        object.__setattr__(self, "name", _require_text(self.name, "负债名"))
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        object.__setattr__(self, "amount", _to_decimal(self.amount, "amount"))
        object.__setattr__(
            self, "ownership_ratio", _to_decimal(self.ownership_ratio, "ownership_ratio")
        )
        if self.ownership_ratio <= 0:
            raise ValidationError("持有比例必须为正：%r" % self.ownership_ratio)
        if self.amount < 0:
            raise ValidationError("负债余额不能为负：%r" % self.amount)


@dataclass(frozen=True)
class CashBalance:
    """一个币种的现金余额。"""

    currency: str
    amount: Decimal
    account_id: Optional[str] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        object.__setattr__(self, "amount", _to_decimal(self.amount, "amount"))
        if self.amount < 0:
            raise ValidationError(
                "现金余额不能为负：%r（欠款要记成负债，不是负现金）" % self.amount
            )


@dataclass(frozen=True)
class ValuationInput:
    """一次净资产计算的**全部**输入。

    刻意做成不可变的值对象：输入一旦定下来，这次计算就定下来了 ——
    这是"同一 `data_revision` 重复计算逐字节一致"的前提。
    """

    as_of_date: date
    base_currency: str
    assets: Tuple[AssetPosition, ...] = ()
    liabilities: Tuple[LiabilityBalance, ...] = ()
    cash: Tuple[CashBalance, ...] = ()
    #: 调用方**没法表达成一条持仓/负债**、但必须让人看见的项
    #: （例：负债压根没记余额 —— 分不清"确实还欠 0"和"没记"）。
    #: 它们不进合计，但会出现在 ``BalanceSheet.unvalued`` 里。
    unvalued: Tuple[UnvaluedItem, ...] = ()
    fx: object = None                      # 汇率查询器（见下）
    calculation_version: str = CALCULATION_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "base_currency", normalize_currency(self.base_currency)
        )
        if not isinstance(self.as_of_date, date):
            raise ValidationError("as_of_date 必须是日期：%r" % (self.as_of_date,))
        object.__setattr__(self, "assets", tuple(self.assets))
        object.__setattr__(self, "liabilities", tuple(self.liabilities))
        object.__setattr__(self, "cash", tuple(self.cash))
        object.__setattr__(self, "unvalued", tuple(self.unvalued))
        if not isinstance(self.calculation_version, str) or not self.calculation_version.strip():
            raise ValidationError("calculation_version 不能为空")


def _convert(amount: Decimal, currency: str, base: str, as_of: date, fx):
    """把一个金额折算成本位币。

    返回 ``(base_amount, rate, rate_date, source_id)``；**取不到汇率返回
    ``None``** —— 不许用 0 或 1 兜底（那会把"缺汇率"变成"汇率是 1"）。
    """
    if currency == base:
        return (amount, Decimal(1), as_of, None)
    if fx is None:
        return None
    lookup = getattr(fx, "lookup", None)
    if callable(lookup):
        hit = lookup(currency, base, as_of)
        if hit is None:
            return None
        rate = getattr(hit, "rate", None)
        if rate is None:
            return None
        rate_date = getattr(hit, "rate_date", as_of)
        source_id = getattr(hit, "source_id", None)
        return (amount * _to_decimal(rate, "rate"), _to_decimal(rate, "rate"), rate_date, source_id)
    rate_fn = getattr(fx, "rate", None)
    if not callable(rate_fn):
        return None
    rate = rate_fn(currency, base, as_of)
    if rate is None:
        return None
    rate = _to_decimal(rate, "rate")
    return (amount * rate, rate, as_of, None)


def _check_no_double_count(
    assets: Sequence[AssetPosition],
    liabilities: Sequence[LiabilityBalance],
) -> Dict[str, str]:
    """守卫：**房产与房贷不得重复计入**。

    资产端如果已经声明自己是"净值"（扣过对应负债），负债端又扣一次，
    这笔债就被扣了两遍 —— 净资产凭空少一块。引擎直接报错，不许"算出来再说"。

    返回 ``{asset_id: liability_id}``（合法的抵押关联），供调用方查阅。
    """
    liability_ids = {li.liability_id for li in liabilities}
    links: Dict[str, str] = {}
    for asset in assets:
        linked = asset.linked_liability_id
        if not linked:
            continue
        if linked not in liability_ids:
            # 关联的负债不在这张表里 —— 那不是重复计入（根本没扣）。
            # 记下来，读者能看见"这笔资产抵押给了什么"。
            links[asset.asset_id] = linked
            continue
        if asset.amount_basis == AMOUNT_BASIS_NET:
            raise ValidationError(
                "资产 %s 的金额已经是净值（扣过负债 %s），负债端又扣了一遍"
                " —— 同一笔债被扣了两次。资产端请用毛值，或不要再扣这笔负债。"
                % (asset.asset_id, linked)
            )
        links[asset.asset_id] = linked
    return links


def compute_balance_sheet(inp: ValuationInput) -> BalanceSheet:
    """算一张资产负债表。

    口径
    ----
    * 现金算资产（它是家庭的钱）。
    * 资产按 ``ownership_ratio`` 折算后计入；负债同样按比例计入。
    * **缺估值 / 缺汇率的项不计入合计**，但进 ``unvalued`` 清单。
    * 输出按 id 排序 —— **同样的输入，顺序也一样**（逐字节一致的前提）。
    """
    base = inp.base_currency
    as_of = inp.as_of_date

    assets = sorted(inp.assets, key=lambda a: a.asset_id)
    liabilities = sorted(inp.liabilities, key=lambda li: li.liability_id)
    cash = sorted(inp.cash, key=lambda c: (c.currency, c.account_id or ""))

    links = _check_no_double_count(assets, liabilities)

    asset_lines: List[AssetLine] = []
    liability_lines: List[LiabilityLine] = []
    unvalued: List[UnvaluedItem] = []
    total_assets = _ZERO
    total_liabilities = _ZERO

    # ---- 现金 ----
    for entry in cash:
        converted = _convert(entry.amount, entry.currency, base, as_of, inp.fx)
        if converted is None:
            unvalued.append(
                UnvaluedItem(
                    subject_type="asset",
                    subject_id="cash:%s" % (entry.account_id or entry.currency),
                    name="现金 %s" % entry.currency,
                    currency=entry.currency,
                    reason=REASON_MISSING_FX,
                )
            )
            continue
        base_amount, rate, rate_date, source_id = converted
        asset_lines.append(
            AssetLine(
                asset_id="cash:%s" % (entry.account_id or entry.currency),
                name="现金 %s" % entry.currency,
                currency=entry.currency,
                amount=entry.amount,
                base_amount=base_amount,
                fx_rate=rate,
                fx_rate_date=rate_date,
                fx_source_id=source_id,
                account_id=entry.account_id,
                method="CASH",
            )
        )
        total_assets += base_amount

    # ---- 资产 ----
    for asset in assets:
        if asset.amount is None:
            unvalued.append(
                UnvaluedItem(
                    subject_type="asset",
                    subject_id=asset.asset_id,
                    name=asset.name,
                    currency=asset.currency,
                    reason=REASON_NO_VALUATION,
                )
            )
            continue
        converted = _convert(asset.amount, asset.currency, base, as_of, inp.fx)
        if converted is None:
            unvalued.append(
                UnvaluedItem(
                    subject_type="asset",
                    subject_id=asset.asset_id,
                    name=asset.name,
                    currency=asset.currency,
                    reason=REASON_MISSING_FX,
                )
            )
            continue
        base_amount, rate, rate_date, source_id = converted
        share = base_amount * asset.ownership_ratio
        asset_lines.append(
            AssetLine(
                asset_id=asset.asset_id,
                name=asset.name,
                currency=asset.currency,
                amount=asset.amount,
                base_amount=share,
                fx_rate=rate,
                fx_rate_date=rate_date,
                fx_source_id=source_id,
                valuation_id=asset.valuation_id,
                method=asset.method,
                quality_status=asset.quality_status,
                account_id=asset.account_id,
                ownership_ratio=asset.ownership_ratio,
            )
        )
        total_assets += share

    # ---- 负债 ----
    for liability in liabilities:
        converted = _convert(liability.amount, liability.currency, base, as_of, inp.fx)
        if converted is None:
            unvalued.append(
                UnvaluedItem(
                    subject_type="liability",
                    subject_id=liability.liability_id,
                    name=liability.name,
                    currency=liability.currency,
                    reason=REASON_MISSING_FX,
                )
            )
            continue
        base_amount, rate, rate_date, source_id = converted
        share = base_amount * liability.ownership_ratio
        liability_lines.append(
            LiabilityLine(
                liability_id=liability.liability_id,
                name=liability.name,
                currency=liability.currency,
                amount=liability.amount,
                base_amount=share,
                fx_rate=rate,
                fx_rate_date=rate_date,
                fx_source_id=source_id,
                source=liability.source,
                account_id=liability.account_id,
                ownership_ratio=liability.ownership_ratio,
            )
        )
        total_liabilities += share

    net_worth = total_assets - total_liabilities
    # 调用方带来的"没法表达成一条"的项（例：没记余额的负债）也要露脸。
    unvalued.extend(inp.unvalued)
    # 排序：同样的输入 → 同样的顺序（逐字节一致的前提）。
    unvalued.sort(key=lambda item: (item.subject_type, item.subject_id))
    sheet = BalanceSheet(
        as_of_date=as_of,
        base_currency=base,
        asset_lines=asset_lines,
        liability_lines=liability_lines,
        total_assets=total_assets,
        total_liabilities=total_liabilities,
        net_worth=net_worth,
        unvalued=unvalued,
    )
    # 抵押关联挂到表上（读者要看得见"这笔房贷抵的是这套房"）。
    if links:
        object.__setattr__(sheet, "linked_liabilities", dict(links))
    return sheet
