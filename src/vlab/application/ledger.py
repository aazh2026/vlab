# -*- coding: utf-8 -*-
"""账本服务 / Ledger service —— 写入侧的唯一入口。

这一层做什么
------------
把"用户做了一件事"翻译成"库里多了或改了几行"，并且守住三条纪律：

1. **一次操作一个事务。** 交易 + 派生现金流水 + 审计事件要么全成，要么全不成。
2. **每次写入都留审计。** 谁、什么时候、把什么改成了什么、为什么。
3. **不删东西。** 交易错了用冲正（一条 ``ADJUSTMENT`` 指回原记录），
   资产错了用归档（``status='ARCHIVED'``），仓库层连 ``delete`` 方法都没有。

这一层不做什么
--------------
* **不写 SQL。** 只用仓储（``infrastructure``）—— 见
  ``docs/architecture/MODULE_BOUNDARIES.md`` 的 B8。
* **不做估值计算。** 净值、配置比、走势图是 Phase 5 的引擎的活。
* **不判断行情好不好。** 数据质量是 Phase 4 的闸。

现金流水的一个约定
------------------
``cash_flows.amount`` **带符号**：正数是现金流入，负数是现金流出；
``flow_type`` 说明这笔钱**是什么性质**（``EXPENSE`` / ``INCOME`` / ``DIVIDEND`` …）。
两者分工明确：看符号就知道钱往哪边走，看类型就知道为什么。

一笔交易最多产生**一条**现金流水（数据库上有部分唯一索引兜底），
所以"导入券商完整流水后再手工记一笔买入"这种重复计账在存储层就被挡住了。
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

from ..core.errors import MissingDataError, ValidationError
from ..domains.accounts.models import Account
from ..domains.assets.models import Asset, AssetCategory, FinancialInstrument
from ..domains.holdings.models import Holding
from ..domains.liabilities.models import Liability, LiabilitySnapshot
from ..domains.transactions.models import (
    STATUS_POSTED,
    STATUS_REVERSED,
    TX_ADJUSTMENT,
    TX_BUY,
    TX_DEPOSIT,
    TX_DIVIDEND,
    TX_FEE,
    TX_INTEREST,
    TX_SELL,
    TX_SPLIT,
    TX_TRANSFER,
    TX_WITHDRAW,
    CashFlow,
    Transaction,
)
from ..domains.valuation.models import Valuation
from ..domains.wealth.models import Household
from ..domains.wealth.rules import (
    HoldingGap,
    PositionState,
    cash_balances,
    detect_reconciliation_gaps,
    rebuild_holdings,
)
from ..infrastructure.database.connection import Database
from ..infrastructure.database.repositories import (
    AccountRepository,
    AssetRepository,
    AuditEventRepository,
    CategoryRepository,
    CashFlowRepository,
    HoldingRepository,
    HouseholdRepository,
    InstrumentRepository,
    LiabilityRepository,
    LiabilitySnapshotRepository,
    TransactionRepository,
    ValuationRepository,
)

__all__ = ["LedgerService", "new_id"]


def new_id(prefix: str) -> str:
    """生成一个带前缀的短 id（``tx_1f3c9a2b7d40``）。"""
    return "%s_%s" % (prefix, uuid4().hex[:12])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _money(value: Optional[Decimal]) -> Optional[str]:
    if value is None:
        return None
    return format(Decimal(str(value)), "f")


#: 交易类型 → 派生现金流水的类型。
#: 注意 ``TRANSFER`` 与 ``SPLIT`` 不在表里：转账在账户之间搬，家庭现金净额为零；
#: 拆股不涉及现金。给它们硬造一条流水，等于在账上凭空多一笔。
_FLOW_FOR_TRANSACTION = {
    TX_BUY: "EXPENSE",
    TX_SELL: "INCOME",
    TX_DEPOSIT: "INCOME",
    TX_WITHDRAW: "EXPENSE",
    TX_DIVIDEND: "DIVIDEND",
    TX_INTEREST: "INTEREST",
    TX_FEE: "FEE",
}

#: 现金方向：+1 流入，-1 流出。
_FLOW_SIGN = {
    "INCOME": 1,
    "DIVIDEND": 1,
    "INTEREST": 1,
    "EXPENSE": -1,
    "FEE": -1,
    "TAX": -1,
    "RENT": -1,
}


def _tx_snapshot(tx: Transaction) -> Dict[str, Any]:
    """交易的审计快照（JSON 友好）。"""
    return {
        "id": tx.id,
        "type": tx.transaction_type,
        "date": tx.transaction_date.isoformat(),
        "amount": _money(tx.amount),
        "currency": tx.currency,
        "quantity": _money(tx.quantity),
        "unit_price": _money(tx.unit_price),
        "fee": _money(tx.fee),
        "asset_id": tx.asset_id,
        "account_id": tx.account_id,
        "status": tx.status,
        "reverses_id": tx.reverses_id,
        "external_reference": tx.external_reference,
    }


def _hh_snapshot(hh: Household) -> Dict[str, Any]:
    return {
        "id": hh.id,
        "name": hh.name,
        "base_currency": hh.base_currency,
        "timezone": hh.timezone,
    }


def _account_snapshot(acct: Account) -> Dict[str, Any]:
    return {
        "id": acct.id,
        "household_id": acct.household_id,
        "name": acct.name,
        "account_type": acct.account_type,
        "currency": acct.currency,
        "status": acct.status,
    }


def _asset_snapshot(asset: Asset) -> Dict[str, Any]:
    return {
        "id": asset.id,
        "household_id": asset.household_id,
        "name": asset.name,
        "asset_type": asset.asset_type,
        "currency": asset.currency,
        "category_id": asset.category_id,
        "account_id": asset.account_id,
        "instrument_id": asset.instrument_id,
        "ownership_ratio": _money(asset.ownership_ratio),
        "status": asset.status,
    }


def _liability_snapshot(liab: Liability) -> Dict[str, Any]:
    return {
        "id": liab.id,
        "household_id": liab.household_id,
        "name": liab.name,
        "liability_type": liab.liability_type,
        "currency": liab.currency,
        "original_principal": _money(liab.original_principal),
        "outstanding_principal": _money(liab.outstanding_principal),
        "ownership_ratio": _money(liab.ownership_ratio),
        "status": liab.status,
    }


def _valuation_snapshot(val: Valuation) -> Dict[str, Any]:
    return {
        "id": val.id,
        "asset_id": val.asset_id,
        "valuation_date": val.valuation_date.isoformat(),
        "amount": _money(val.amount),
        "currency": val.currency,
        "method": val.method,
        "quality_status": val.quality_status,
    }


class LedgerService:
    """财富账本的写入侧。

    用法::

        with Database("vlab.db") as db:
            db.migrate()
            ledger = LedgerService(db)
            hh = ledger.create_household("我的家")
            ...
    """

    def __init__(self, database: Database):
        self.db = database
        conn = database.connection
        self.households = HouseholdRepository(conn)
        self.accounts = AccountRepository(conn)
        self.categories = CategoryRepository(conn)
        self.instruments = InstrumentRepository(conn)
        self.assets = AssetRepository(conn)
        self.holding_rows = HoldingRepository(conn)
        self.liabilities = LiabilityRepository(conn)
        self.liability_snapshots = LiabilitySnapshotRepository(conn)
        self.transactions = TransactionRepository(conn)
        self.cash_flow_rows = CashFlowRepository(conn)
        self.valuations = ValuationRepository(conn)
        self.audit_events = AuditEventRepository(conn)

    # -- 审计 ----------------------------------------------------------
    def _audit(
        self,
        entity_type: str,
        entity_id: str,
        action: str,
        before: Optional[Dict[str, Any]] = None,
        after: Optional[Dict[str, Any]] = None,
        reason: Optional[str] = None,
    ) -> None:
        self.audit_events.record(
            new_id("aud"),
            entity_type,
            entity_id,
            action,
            before,
            after,
            reason,
        )

    def audit_trail(self, entity_type: str, entity_id: str) -> List[Dict[str, Any]]:
        """某个对象的审计流水（按时间排序）。"""
        return self.audit_events.list_for_entity(entity_type, entity_id)

    # -- 家庭 / 账户 / 分类 / 标的 / 资产 --------------------------------
    def create_household(
        self,
        name: str,
        base_currency: str = "CNY",
        timezone: str = "Asia/Shanghai",
        household_id: Optional[str] = None,
    ) -> Household:
        hh = Household(
            id=household_id or new_id("hh"),
            name=name,
            base_currency=base_currency,
            timezone=timezone,
            created_at=_now(),
            updated_at=_now(),
        )
        with self.db.transaction():
            self.households.save(hh)
            self._audit("household", hh.id, "create", after=_hh_snapshot(hh))
        return hh

    def create_account(
        self,
        household_id: str,
        name: str,
        account_type: str,
        currency: str,
        institution: Optional[str] = None,
        account_id: Optional[str] = None,
    ) -> Account:
        self._require_household(household_id)
        acct = Account(
            id=account_id or new_id("acct"),
            household_id=household_id,
            name=name,
            account_type=account_type,
            currency=currency,
            institution=institution,
            created_at=_now(),
            updated_at=_now(),
        )
        with self.db.transaction():
            self.accounts.save(acct)
            self._audit("account", acct.id, "create", after=_account_snapshot(acct))
        return acct

    def create_category(
        self,
        code: str,
        name: str,
        asset_class: str,
        parent_id: Optional[str] = None,
        category_id: Optional[str] = None,
    ) -> AssetCategory:
        cat = AssetCategory(
            id=category_id or new_id("cat"),
            code=code,
            name=name,
            asset_class=asset_class,
            parent_id=parent_id,
        )
        with self.db.transaction():
            self.categories.save(cat)
            self._audit("asset_category", cat.id, "create", after={"code": code})
        return cat

    def create_instrument(
        self,
        symbol: str,
        market: str,
        currency: str,
        quote_source: Optional[str] = None,
        instrument_id: Optional[str] = None,
    ) -> FinancialInstrument:
        inst = FinancialInstrument(
            id=instrument_id or new_id("inst"),
            symbol=symbol,
            market=market,
            currency=currency,
            quote_source=quote_source,
        )
        with self.db.transaction():
            self.instruments.save(inst)
            self._audit(
                "instrument", inst.id, "create", after={"symbol": symbol, "market": market}
            )
        return inst

    def create_asset(
        self,
        household_id: str,
        name: str,
        asset_type: str,
        currency: str,
        category_id: Optional[str] = None,
        account_id: Optional[str] = None,
        instrument_id: Optional[str] = None,
        subtype: Optional[str] = None,
        acquisition_date: Optional[date] = None,
        valuation_method: str = "MANUAL",
        market_symbol: Optional[str] = None,
        ownership_ratio: Decimal = Decimal(1),
        description: Optional[str] = None,
        asset_id: Optional[str] = None,
    ) -> Asset:
        self._require_household(household_id)
        if account_id is not None:
            self._require_same_household(household_id, account_id=account_id)
        if category_id is not None and self.categories.get(category_id) is None:
            raise MissingDataError("资产分类不存在：%s" % category_id)
        if instrument_id is not None and self.instruments.get(instrument_id) is None:
            raise MissingDataError("金融标的不存在：%s" % instrument_id)
        asset = Asset(
            id=asset_id or new_id("asset"),
            household_id=household_id,
            name=name,
            asset_type=asset_type,
            currency=currency,
            category_id=category_id,
            account_id=account_id,
            instrument_id=instrument_id,
            subtype=subtype,
            acquisition_date=acquisition_date,
            valuation_method=valuation_method,
            market_symbol=market_symbol,
            ownership_ratio=ownership_ratio,
            description=description,
            created_at=_now(),
            updated_at=_now(),
        )
        with self.db.transaction():
            self.assets.save(asset)
            self._audit("asset", asset.id, "create", after=_asset_snapshot(asset))
        return asset

    def archive_asset(self, asset_id: str, reason: Optional[str] = None) -> None:
        """归档资产（不删行）。"""
        asset = self.assets.get(asset_id)
        if asset is None:
            raise MissingDataError("资产不存在：%s" % asset_id)
        before = _asset_snapshot(asset)
        with self.db.transaction():
            self.assets.archive(asset_id)
            self._audit("asset", asset_id, "archive", before=before, reason=reason)

    def archive_account(self, account_id: str, reason: Optional[str] = None) -> None:
        acct = self.accounts.get(account_id)
        if acct is None:
            raise MissingDataError("账户不存在：%s" % account_id)
        before = _account_snapshot(acct)
        with self.db.transaction():
            self.accounts.archive(account_id)
            self._audit("account", account_id, "archive", before=before, reason=reason)

    # -- 交易 ----------------------------------------------------------
    def record_transaction(self, tx: Transaction, rebuild: bool = True) -> Transaction:
        """记一笔交易：交易 + 派生现金流水 + 审计事件，一个事务。

        ``rebuild=False`` 时**不**重建持仓投影 —— 批量导入时逐笔重建是 O(n²)，
        1000 行就是 50 万次重算。导入批次结束时重建一次就够。

        同一个 id 重复提交是**幂等**的：第二次原样返回，不会重复记账。

        **每笔交易都要有账户。** 账本要知道这笔钱放在哪儿；
        不知道放哪儿的数据属于"还没想清楚"，先别写进来 ——
        与其存一条说不清归属的记录，不如让用户先补上账户。
        """
        existing = self.transactions.get(tx.id)
        if existing is not None:
            return existing
        if not tx.account_id:
            raise ValidationError(
                "交易 %s 没有账户 —— 账本要知道这笔钱放在哪个账户下" % tx.id
            )
        with self.db.transaction():
            self._require_same_household(
                tx.household_id, asset_id=tx.asset_id, account_id=tx.account_id
            )
            self.transactions.save(tx)
            self._write_derived_cash_flow(tx)
            self._audit("transaction", tx.id, "create", after=_tx_snapshot(tx))
        if rebuild:
            # 投影说的是"现在手上有什么"，所以按**最新一笔交易**算，
            # 不是按这一笔的日期 —— 补录一笔更早的流水不该把投影退回去。
            self.rebuild_holdings(tx.household_id)
        return tx

    def reverse_transaction(
        self,
        transaction_id: str,
        reason: Optional[str] = None,
        reversal_date: Optional[date] = None,
    ) -> Transaction:
        """冲正一笔交易。

        做法：新建一条 ``ADJUSTMENT`` 指向原记录 + 原记录置 ``REVERSED``。
        **不删任何行** —— 历史是事实，错了只能补一条说明它错了的记录。
        """
        original = self.transactions.get(transaction_id)
        if original is None:
            raise MissingDataError("交易不存在：%s" % transaction_id)
        if original.status != STATUS_POSTED:
            raise ValidationError(
                "交易 %s 已经不是 POSTED（当前 %s），不能再次冲正"
                % (transaction_id, original.status)
            )
        if original.transaction_type == TX_ADJUSTMENT:
            raise ValidationError("冲正交易不能被再次冲正：%s" % transaction_id)
        when = reversal_date or date.today()
        if when < original.transaction_date:
            raise ValidationError(
                "冲正日期 %s 不能早于原交易日期 %s"
                % (when, original.transaction_date)
            )
        reversal = Transaction(
            id=new_id("tx"),
            household_id=original.household_id,
            asset_id=original.asset_id,
            transaction_type=TX_ADJUSTMENT,
            transaction_date=when,
            valid_at=when,
            amount=original.amount,
            currency=original.currency,
            account_id=original.account_id,
            quantity=original.quantity,
            unit_price=original.unit_price,
            fee=Decimal(0),
            reverses_id=original.id,
            notes=reason,
            created_at=_now(),
        )
        with self.db.transaction():
            self.transactions.save(reversal)
            self.transactions.mark_reversed(original.id)
            self._write_derived_cash_flow(reversal)
            self._audit(
                "transaction",
                reversal.id,
                "reverse",
                before=_tx_snapshot(original),
                after=_tx_snapshot(reversal),
                reason=reason,
            )
        self.rebuild_holdings(original.household_id, as_of_date=when)
        return reversal

    def record_cash_flow(self, flow: CashFlow) -> bool:
        """手工记一笔现金流水。返回是否真的记进去了。"""
        with self.db.transaction():
            self.cash_flow_rows.save(flow)
            self._audit(
                "cash_flow",
                flow.id,
                "create",
                after={
                    "flow_type": flow.flow_type,
                    "amount": _money(flow.amount),
                    "currency": flow.currency,
                    "source_type": flow.source_type,
                },
            )
        return True

    # -- 负债 ----------------------------------------------------------
    def record_liability(self, liability: Liability) -> Liability:
        self._require_household(liability.household_id)
        if liability.account_id is not None:
            self._require_same_household(liability.household_id, account_id=liability.account_id)
        with self.db.transaction():
            self.liabilities.save(liability)
            self._audit(
                "liability", liability.id, "create", after=_liability_snapshot(liability)
            )
        return liability

    def record_liability_snapshot(self, snapshot: LiabilitySnapshot) -> LiabilitySnapshot:
        """记一笔负债快照（还了多少本金）。"""
        liability = self.liabilities.get(snapshot.liability_id)
        if liability is None:
            raise MissingDataError("负债不存在：%s" % snapshot.liability_id)
        with self.db.transaction():
            self.liability_snapshots.save(snapshot)
            self._audit(
                "liability_snapshot",
                snapshot.id,
                "create",
                after={
                    "liability_id": snapshot.liability_id,
                    "as_of_date": snapshot.as_of_date.isoformat(),
                    "outstanding_principal": _money(snapshot.outstanding_principal),
                    "currency": snapshot.currency,
                    "source": snapshot.source,
                },
            )
        return snapshot

    # -- 估值 ----------------------------------------------------------
    def record_valuation(self, valuation: Valuation) -> Valuation:
        if self.assets.get(valuation.asset_id) is None:
            raise MissingDataError("资产不存在：%s" % valuation.asset_id)
        with self.db.transaction():
            self.valuations.save(valuation)
            self._audit(
                "valuation", valuation.id, "create", after=_valuation_snapshot(valuation)
            )
        return valuation

    # -- 持仓投影 -------------------------------------------------------
    def rebuild_holdings(
        self, household_id: str, as_of_date: Optional[date] = None
    ) -> Dict[Tuple[str, str], PositionState]:
        """从交易流水重算持仓投影并写回 ``holdings`` 表。

        持仓是**投影**，事实来源永远是流水。这条函数是"投影能重建"的证明。

        ``as_of_date=None`` 表示"截至**最新一笔交易**" —— 这是投影的常态：
        投影说的是"现在手上有什么"。指定 ``as_of_date`` 则是回看某一天，
        算完会**把表里的投影换成那一天的**（回看就是回看，不留两套）。
        """
        txs = self.transactions.list_by_household(household_id)
        if as_of_date is not None:
            txs = [t for t in txs if t.transaction_date <= as_of_date]
        else:
            as_of_date = max((t.transaction_date for t in txs), default=None)
        states = rebuild_holdings(txs, household_id=household_id)
        rows = [
            state.to_holding(household_id, as_of_date)
            for state in states.values()
            if state.quantity != 0
        ]
        with self.db.transaction():
            self.holding_rows.replace_for_household(household_id, rows)
            self._audit(
                "holding",
                household_id,
                "rebuild",
                after={"count": len(rows), "as_of_date": as_of_date.isoformat() if as_of_date else None},
            )
        return states

    def holdings(self, household_id: str) -> List[Holding]:
        """读回投影（``holdings`` 表里的东西）。"""
        return self.holding_rows.list_by_household(household_id)

    def reconcile_holdings(
        self, household_id: str, expected: Sequence[Holding]
    ) -> List[HoldingGap]:
        """拿投影和外部对账单比一比 —— 对不上要说出来。"""
        return detect_reconciliation_gaps(self.holdings(household_id), expected)

    # -- 现金 ----------------------------------------------------------
    def cash_balances(self, household_id: str) -> Dict[str, Decimal]:
        """从**交易流水**重算各币种现金余额。"""
        return cash_balances(self.transactions.list_by_household(household_id))

    def cash_balances_from_flows(
        self, household_id: str, start: Optional[date] = None, end: Optional[date] = None
    ) -> Dict[str, Decimal]:
        """从**现金流水表**重算各币种现金余额。

        跟 :meth:`cash_balances` 应当一致；不一致说明有重复计账或漏记 ——
        用 :meth:`verify_cash_consistency` 查。
        """
        totals: Dict[str, Decimal] = {}
        for flow in self.cash_flow_rows.list_by_household(household_id, start, end):
            totals[flow.currency] = totals.get(flow.currency, Decimal(0)) + flow.amount
        return totals

    def verify_cash_consistency(self, household_id: str) -> Dict[str, Any]:
        """流水算的现金 vs 交易算的现金，对不上就点名。

        这是 R3「一笔交易只产生一次现金变动」的守卫：
        重复计账或漏记都会在这里露馅，而不是悄悄把净资产算错。
        """
        from_tx = self.cash_balances(household_id)
        from_flow = self.cash_balances_from_flows(household_id)
        currencies = sorted(set(from_tx) | set(from_flow))
        differences = {
            cur: from_flow.get(cur, Decimal(0)) - from_tx.get(cur, Decimal(0))
            for cur in currencies
            if from_flow.get(cur, Decimal(0)) != from_tx.get(cur, Decimal(0))
        }
        return {
            "ok": not differences,
            "from_transactions": {k: _money(v) for k, v in sorted(from_tx.items())},
            "from_cash_flows": {k: _money(v) for k, v in sorted(from_flow.items())},
            "differences": {k: _money(v) for k, v in sorted(differences.items())},
        }

    # -- 内部校验 -------------------------------------------------------
    def _require_household(self, household_id: str) -> Household:
        hh = self.households.get(household_id)
        if hh is None:
            raise MissingDataError("家庭不存在：%s" % household_id)
        return hh

    def _require_same_household(
        self,
        household_id: str,
        asset_id: Optional[str] = None,
        account_id: Optional[str] = None,
    ) -> None:
        """资产与账户必须属于同一个家庭（R13）。

        数据库上有复合外键兜底，但外键的报错是 "FOREIGN KEY constraint failed"，
        看不出是谁跟谁打架 —— 这里先说人话。
        """
        if asset_id is not None:
            asset = self.assets.get(asset_id)
            if asset is None:
                raise MissingDataError("资产不存在：%s" % asset_id)
            if asset.household_id != household_id:
                raise ValidationError(
                    "资产 %s 属于家庭 %s，不属于 %s"
                    % (asset_id, asset.household_id, household_id)
                )
        if account_id is not None:
            acct = self.accounts.get(account_id)
            if acct is None:
                raise MissingDataError("账户不存在：%s" % account_id)
            if acct.household_id != household_id:
                raise ValidationError(
                    "账户 %s 属于家庭 %s，不属于 %s"
                    % (account_id, acct.household_id, household_id)
                )

    def _write_derived_cash_flow(self, tx: Transaction) -> bool:
        """给一笔交易派生现金流水。

        * ``TRANSFER`` / ``SPLIT`` **不产生**流水（家里现金净额不变 / 不涉及现金）。
        * 冲正交易派生一条**反向**流水（``flow_type='ADJUSTMENT'``，金额取反）。
        """
        flow_type: Optional[str] = None
        amount = tx.amount
        if tx.transaction_type == TX_ADJUSTMENT:
            original = (
                self.transactions.get(tx.reverses_id) if tx.reverses_id else None
            )
            if original is None:
                raise MissingDataError(
                    "冲正交易 %s 找不到原交易 %s" % (tx.id, tx.reverses_id)
                )
            original_flow = _FLOW_FOR_TRANSACTION.get(original.transaction_type)
            if original_flow is None:
                return False
            sign = _FLOW_SIGN.get(original_flow, 1)
            flow_type = "ADJUSTMENT"
            amount = -(sign * original.amount)
        else:
            flow_type = _FLOW_FOR_TRANSACTION.get(tx.transaction_type)
            if flow_type is None:
                return False
            amount = _FLOW_SIGN.get(flow_type, 1) * tx.amount
        flow = CashFlow(
            id=new_id("cf"),
            household_id=tx.household_id,
            flow_type=flow_type,
            flow_date=tx.transaction_date,
            valid_at=tx.valid_at,
            amount=amount,
            currency=tx.currency,
            asset_id=tx.asset_id,
            account_id=tx.account_id,
            source_type="transaction",
            source_reference=tx.id,
            recorded_at=_now(),
        )
        return self.transactions.record_cash_flow(flow)
