# -*- coding: utf-8 -*-
"""账本侧净资产计算服务 / Ledger-side net worth service.

这一层是**装配层**
------------------
领域层的 :func:`vlab.domains.wealth.valuation.compute_balance_sheet` 是纯函数，
只认输入；这一层负责**从库里把输入凑齐**，然后把算出来的结果**写成快照**。

它做什么
--------
* 按**时点**（``as_of``）拼出当时的账：只取那天之前的交易、那天之前的估值、
  那天之前的负债余额。
* 按**认知时点**（``known_at``）挑估值：只认当时已经录进来的那些
  （见 :mod:`vlab.domains.wealth.timeline`）。
* 算出资产负债表，标出**没完成估值**的项。
* 算一个 ``data_revision``（输入指纹），把结果写成快照。
  **同一份输入重算一次，数字逐字节相同。**

它不做什么
----------
* 不改估值、不补估值、不猜价格 —— 缺就是缺，标出来。
* 不写 SQL（仓储层才有资格）。
* 不拿**今天的**价格去回填**历史**（``as_of`` 之内的数据才准）。

现金算哪一份
------------
账本里"银行存款"是**一条资产**（``asset_type == "cash"``），
它的金额来自估值 —— 和其他资产一样。

那流水算出来的现金余额呢？它是**另一份证据**，不是资产负债表上的第二行。
把它再当一行加进去，同一笔钱就被算了两遍。所以：

* **资产负债表**用估值（银行存款也在里面）；
* **核对**用流水（:meth:`WealthService.cash_check`）—— 两份对不上就点名。

对不上通常是三种情况：现金资产没估值、流水漏记、估值过期。
**都不许悄悄取一个数了事** —— 对不上要说出来。
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.currency import FxRate, InMemoryFxTable
from ..core.errors import MissingDataError, ValidationError
from ..domains.wealth.models import (
    REASON_NO_VALUATION,
    BalanceSheet,
    UnvaluedItem,
    WealthSnapshot,
)
from ..domains.wealth.rules import cash_balances, rebuild_holdings
from ..domains.wealth.timeline import (
    HistoricalFact,
    compare_views,
    select_fact,
)
from ..domains.wealth.valuation import (
    AMOUNT_BASIS_GROSS,
    CALCULATION_VERSION,
    AssetPosition,
    LiabilityBalance,
    ValuationInput,
    compute_balance_sheet,
)
from ..infrastructure.database.connection import Database
from ..infrastructure.database.repositories import (
    AssetRepository,
    CashFlowRepository,
    FxRateRepository,
    HouseholdRepository,
    LiabilityRepository,
    LiabilitySnapshotRepository,
    TransactionRepository,
    ValuationRepository,
    WealthSnapshotRepository,
)

__all__ = ["WealthService", "balance_sheet_payload"]

_ZERO = Decimal(0)


def balance_sheet_payload(sheet: BalanceSheet) -> Dict[str, Any]:
    """把一张表变成**可逐字节比较**的载荷。

    所有金额都是**字符串**（Decimal 的原样表示）—— 不经过 float，
    所以比较的是真数字，不是它们的二进制近似。
    """
    return {
        "as_of_date": sheet.as_of_date.isoformat(),
        "base_currency": sheet.base_currency,
        "total_assets": str(sheet.total_assets),
        "total_liabilities": str(sheet.total_liabilities),
        "net_worth": str(sheet.net_worth),
        "assets": [
            {
                "asset_id": line.asset_id,
                "name": line.name,
                "currency": line.currency,
                "amount": str(line.amount),
                "base_amount": None if line.base_amount is None else str(line.base_amount),
                "fx_rate": None if line.fx_rate is None else str(line.fx_rate),
                "fx_rate_date": None if line.fx_rate_date is None else line.fx_rate_date.isoformat(),
                "ownership_ratio": str(line.ownership_ratio),
                "valuation_id": line.valuation_id,
                "method": line.method,
            }
            for line in sheet.asset_lines
        ],
        "liabilities": [
            {
                "liability_id": line.liability_id,
                "name": line.name,
                "currency": line.currency,
                "amount": str(line.amount),
                "base_amount": None if line.base_amount is None else str(line.base_amount),
                "ownership_ratio": str(line.ownership_ratio),
            }
            for line in sheet.liability_lines
        ],
        "unvalued": [
            {
                "subject_type": item.subject_type,
                "subject_id": item.subject_id,
                "name": item.name,
                "currency": item.currency,
                "reason": item.reason,
            }
            for item in sheet.unvalued
        ],
        "linked_liabilities": dict(sheet.linked_liabilities),
    }


class _FxGateway:
    """把一组汇率包成计算引擎能用的样子（``lookup`` / ``rate``）。

    另外把**用到的那些行**留着 —— ``data_revision`` 要把它们算进去：
    汇率变了，同一个 ``as_of`` 算出来的净资产就变了，那是**另一个版本**。
    """

    def __init__(self, rows: Sequence[FxRate]):
        self.rows: List[FxRate] = list(rows)
        self._table = InMemoryFxTable(self.rows)

    def lookup(self, base: str, quote: str, as_of: date):
        return self._table.lookup(base, quote, as_of)

    def rate(self, base: str, quote: str, as_of: date) -> Optional[Decimal]:
        return self._table.rate(base, quote, as_of)

    def __bool__(self) -> bool:
        return bool(self.rows)


class WealthService:
    """账本侧的净资产计算与快照。"""

    def __init__(self, database: Database):
        self.database = database
        conn = database.connection
        self.households = HouseholdRepository(conn)
        self.assets = AssetRepository(conn)
        self.liabilities = LiabilityRepository(conn)
        self.liability_snapshots = LiabilitySnapshotRepository(conn)
        self.transactions = TransactionRepository(conn)
        self.cash_flows = CashFlowRepository(conn)
        self.valuations = ValuationRepository(conn)
        self.fx_rates = FxRateRepository(conn)
        self.snapshots = WealthSnapshotRepository(conn)

    # -- 装配 ---------------------------------------------------------------

    def _household(self, household_id: str):
        household = self.households.get(household_id)
        if household is None:
            raise MissingDataError("找不到家庭：%s" % household_id)
        return household

    def _valuation_facts(self, asset_id: str, as_of: date) -> List[HistoricalFact]:
        facts: List[HistoricalFact] = []
        for v in self.valuations.list_for_asset(asset_id, as_of):
            facts.append(
                HistoricalFact(
                    subject_id=asset_id,
                    valid_at=v.valuation_date,
                    recorded_at=v.recorded_at,
                    amount=v.amount,
                    currency=v.currency,
                    method=v.method,
                    quality_status=v.quality_status,
                    source_id=v.source_id,
                    fact_id=v.id,
                )
            )
        return facts

    def _fx_gateway(
        self, currencies: Sequence[str], base: str, as_of: date
    ) -> _FxGateway:
        """凑齐用到的汇率对。

        库里的汇率可能是 ``X→本位币``，也可能是反过来（``本位币→X``）。
        两种都认 —— 方向不对就取倒数。
        """
        rows: List[FxRate] = []
        for currency in sorted(set(currencies)):
            if currency == base:
                continue
            direct = self.fx_rates.latest(currency, base, as_of)
            # 只用 as_of 当天或更早的汇率 —— 未来的汇率不许回填历史。
            # 仓储层已经按日期过滤过一遍，这里再挡一道：
            # 两道闸门的好处是，单点改坏不会悄悄开始用未来的价格。
            if direct is not None and direct.rate_date <= as_of:
                rows.append(direct)
                continue
            inverse = self.fx_rates.latest(base, currency, as_of)
            if inverse is not None and inverse.rate_date <= as_of:
                rows.append(inverse.inverse())
        return _FxGateway(rows)

    def valuation_input(
        self,
        household_id: str,
        as_of: date,
        known_at: Optional[datetime] = None,
    ) -> ValuationInput:
        """拼出 ``as_of`` 那天的计算输入。

        ``known_at`` 给定时按**当时认知**选估值（Actual 视图）；
        不给就是**今天认知**（Restated 视图）。
        """
        household = self._household(household_id)
        base = household.base_currency

        txs = [
            t
            for t in self.transactions.list_by_household(household_id)
            if t.transaction_date <= as_of
        ]
        states = rebuild_holdings(txs, household_id)
        # 持仓数量：事实来源永远是流水（资产表里存的数量只是抄的）。
        quantities: Dict[str, Decimal] = {}
        for (asset_id, _account_id), state in states.items():
            quantities[asset_id] = quantities.get(asset_id, Decimal(0)) + state.quantity

        assets: List[AssetPosition] = []
        currencies: List[str] = []
        for asset in self.assets.list_by_household(household_id):
            if asset.status == "ARCHIVED":
                continue
            facts = self._valuation_facts(asset.id, as_of)
            chosen = select_fact(facts, as_of, known_at)
            if chosen is None:
                # 没有估值 —— **不填零**，标成"未完成估值"。
                quantity = quantities.get(asset.id)
                assets.append(
                    AssetPosition(
                        asset_id=asset.id,
                        name=asset.name,
                        currency=asset.currency,
                        amount=None,
                        quantity=quantity if quantity else None,
                        ownership_ratio=asset.ownership_ratio,
                        method=asset.valuation_method,
                    )
                )
                currencies.append(asset.currency)
                continue
            currencies.append(chosen.currency)
            quantity = quantities.get(asset.id)
            assets.append(
                AssetPosition(
                    asset_id=asset.id,
                    name=asset.name,
                    currency=chosen.currency,
                    amount=chosen.amount,
                    quantity=quantity if quantity else None,
                    ownership_ratio=asset.ownership_ratio,
                    valuation_id=chosen.fact_id,
                    method=chosen.method,
                    quality_status=chosen.quality_status,
                    account_id=asset.account_id,
                    # 账本里的资产估值一律按**毛值**理解（房产市价），
                    # 房贷在负债端单独扣 —— 所以这里永远是 gross。
                    amount_basis=AMOUNT_BASIS_GROSS,
                )
            )

        liabilities: List[LiabilityBalance] = []
        unvalued_liabilities: List[UnvaluedItem] = []
        for liability in self.liabilities.list_by_household(household_id):
            snapshot = self.liability_snapshots.latest(liability.id, as_of)
            if snapshot is not None:
                amount = snapshot.outstanding_principal
            elif liability.outstanding_principal and liability.outstanding_principal > 0:
                amount = liability.outstanding_principal
            else:
                # 既没有余额快照，主表余额又是 0 ——
                # **分不清"确实还欠 0"和"压根没记"**，按没记处理。
                unvalued_liabilities.append(
                    UnvaluedItem(
                        subject_type="liability",
                        subject_id=liability.id,
                        name=liability.name,
                        currency=liability.currency,
                        reason=REASON_NO_VALUATION,
                    )
                )
                currencies.append(liability.currency)
                continue
            currencies.append(liability.currency)
            liabilities.append(
                LiabilityBalance(
                    liability_id=liability.id,
                    name=liability.name,
                    currency=liability.currency,
                    amount=amount,
                    # 持有份额：联名负债只算我这一部分（跟资产侧同一套口径）。
                    ownership_ratio=liability.ownership_ratio,
                    account_id=liability.account_id,
                    source="snapshot" if snapshot is not None else "master",
                )
            )

        fx = self._fx_gateway(currencies, base, as_of)

        return ValuationInput(
            as_of_date=as_of,
            base_currency=base,
            assets=tuple(assets),
            liabilities=tuple(liabilities),
            # 现金**不另起一行**：现金类资产（银行存款）就是一条资产，
            # 它的金额来自估值 —— 和其他资产同一条路。
            # 流水算出的现金余额是另一份证据，只用来核对（见 cash_check）。
            cash=(),
            # 没法表达成一条负债的项（没记余额）—— 不进合计，但要露脸。
            unvalued=tuple(unvalued_liabilities),
            fx=fx,
            calculation_version=CALCULATION_VERSION,
        )

    # -- 现金核对 -------------------------------------------------------------

    def ledger_cash(self, household_id: str, as_of: date) -> Dict[str, Decimal]:
        """账本**流水**算出的现金余额（各币种）。

        这是事实层的口径：钱进来多少、出去了多少，流水说了算。
        它和资产负债表里的"银行存款"是**两份证据**，不是同一个数的两种写法。
        """
        self._household(household_id)
        txs = [
            t
            for t in self.transactions.list_by_household(household_id)
            if t.transaction_date <= as_of
        ]
        return cash_balances(txs)

    def cash_check(
        self,
        household_id: str,
        as_of: date,
        sheet: Optional[BalanceSheet] = None,
    ) -> Dict[str, Any]:
        """流水算出的现金 vs 现金类资产的估值 —— **对不上就点名**。

        对不上的三种常见原因：现金资产没估值、流水漏记、估值过期。
        这里不替谁做主，只把差额摆出来。
        """
        if sheet is None:
            sheet = self.balance_sheet(household_id, as_of)
        cash_ids = {
            asset.id
            for asset in self.assets.list_by_household(household_id)
            if asset.asset_type == "cash" and asset.status != "ARCHIVED"
        }
        valued: Dict[str, Decimal] = {}
        for line in sheet.asset_lines:
            if line.asset_id in cash_ids and line.amount is not None:
                valued[line.currency] = valued.get(line.currency, Decimal(0)) + line.amount
        from_tx = self.ledger_cash(household_id, as_of)
        differences: Dict[str, str] = {}
        for currency in sorted(set(from_tx) | set(valued)):
            tx_amount = from_tx.get(currency, Decimal(0))
            asset_amount = valued.get(currency, Decimal(0))
            if tx_amount != asset_amount:
                differences[currency] = str(asset_amount - tx_amount)
        return {
            "ok": not differences,
            "from_transactions": {c: str(v) for c, v in sorted(from_tx.items())},
            "valued_assets": {c: str(v) for c, v in sorted(valued.items())},
            "differences": differences,
        }

    # -- 计算 ---------------------------------------------------------------

    def balance_sheet(
        self,
        household_id: str,
        as_of: date,
        known_at: Optional[datetime] = None,
    ) -> BalanceSheet:
        inp = self.valuation_input(household_id, as_of, known_at)
        sheet = compute_balance_sheet(inp)
        return sheet

    def payload(
        self,
        household_id: str,
        as_of: date,
        known_at: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """可逐字节比较的结果载荷。

        多带一段 ``cash_reconciliation``：流水算出的现金与银行存款的估值
        差多少。**对不上的时候，这个载荷和快照会一起暴露出来** ——
        不是等到有人对账才发现。
        """
        sheet = self.balance_sheet(household_id, as_of, known_at)
        payload = balance_sheet_payload(sheet)
        payload["cash_reconciliation"] = self.cash_check(household_id, as_of, sheet=sheet)
        return payload

    # -- 版本与快照 ----------------------------------------------------------

    def data_revision(self, inp: ValuationInput, household_id: str) -> str:
        """输入指纹。

        指纹覆盖**所有会影响结果的输入**：资产、负债、现金、汇率、口径版本。
        同样的指纹 → 同样的结果；指纹变了 → 那是**另一个版本**的账。
        """
        payload = {
            "household_id": household_id,
            "as_of_date": inp.as_of_date.isoformat(),
            "base_currency": inp.base_currency,
            "calculation_version": inp.calculation_version,
            "assets": [
                {
                    "asset_id": a.asset_id,
                    "currency": a.currency,
                    "amount": None if a.amount is None else str(a.amount),
                    "quantity": None if a.quantity is None else str(a.quantity),
                    "ownership_ratio": str(a.ownership_ratio),
                    "amount_basis": a.amount_basis,
                    "valuation_id": a.valuation_id,
                    "method": a.method,
                }
                for a in sorted(inp.assets, key=lambda x: x.asset_id)
            ],
            "liabilities": [
                {
                    "liability_id": li.liability_id,
                    "currency": li.currency,
                    "amount": str(li.amount),
                    "ownership_ratio": str(li.ownership_ratio),
                }
                for li in sorted(inp.liabilities, key=lambda x: x.liability_id)
            ],
            "cash": [
                {"currency": c.currency, "amount": str(c.amount)}
                for c in sorted(inp.cash, key=lambda x: (x.currency, x.account_id or ""))
            ],
            # 流水算出的现金也进指纹：它决定核对结果，
            # 变了就说明"账变了"，不该和上次共用一个版本号。
            "ledger_cash": {
                c: str(v)
                for c, v in sorted(self.ledger_cash(household_id, inp.as_of_date).items())
            },
            "fx": [
                {
                    "base_currency": r.base_currency,
                    "quote_currency": r.quote_currency,
                    "rate_date": r.rate_date.isoformat(),
                    "rate": str(r.rate),
                    "source_id": r.source_id,
                }
                for r in sorted(
                    getattr(inp.fx, "rows", []),
                    key=lambda r: (r.base_currency, r.quote_currency, r.rate_date),
                )
            ],
        }
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return "rev:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]

    def snapshot(
        self,
        household_id: str,
        as_of: date,
        known_at: Optional[datetime] = None,
        save: bool = True,
    ) -> WealthSnapshot:
        """算一遍并（可选）写成快照。

        快照 id 是**算出来的**（不是随机 uuid）：同样的输入 → 同样的 id →
        重复计算不会在库里堆出一串一模一样的快照。
        """
        inp = self.valuation_input(household_id, as_of, known_at)
        sheet = compute_balance_sheet(inp)
        revision = self.data_revision(inp, household_id)
        snapshot = WealthSnapshot(
            id="snap:%s:%s:%s" % (household_id, as_of.isoformat(), revision[4:16]),
            household_id=household_id,
            as_of_date=as_of,
            base_currency=inp.base_currency,
            total_assets=sheet.total_assets,
            total_liabilities=sheet.total_liabilities,
            net_worth=sheet.net_worth,
            data_revision=revision,
            calculation_version=inp.calculation_version,
            unvalued=list(sheet.unvalued),
        )
        if save:
            self.snapshots.save(snapshot)
        return snapshot

    # -- 双时间轴 ------------------------------------------------------------

    def restatements(
        self,
        household_id: str,
        as_of: date,
        known_at: datetime,
    ) -> Dict[str, Any]:
        """列出"当时看到的"与"今天重算的"之间的后补修订。"""
        self._household(household_id)
        facts: List[HistoricalFact] = []
        for asset in self.assets.list_by_household(household_id):
            if asset.status == "ARCHIVED":
                continue
            facts.extend(self._valuation_facts(asset.id, as_of))
        comparison = compare_views(facts, as_of, known_at)
        selections = comparison["selections"]
        restated_ids = sorted(comparison["restated_ids"])
        return {
            "as_of": as_of.isoformat(),
            "known_at": known_at.isoformat(),
            "n_restated": comparison["n_restated"],
            "restated_ids": restated_ids,
            "total_difference": str(comparison["total_difference"]),
            # 只列**真的被改过**的那些 —— 这份报告是给"哪些数变了"用的，
            # 没变的项不占位（它们在资产负债表里已经看得见）。
            "items": [selections[sid].to_dict() for sid in restated_ids],
        }
