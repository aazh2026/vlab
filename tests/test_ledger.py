# -*- coding: utf-8 -*-
"""账本服务：写入、审计、冲正、持仓投影。

这一组测试钉住 V1.0 账本的**钱**与**事实**（见
``docs/domain/DOMAIN_MODEL.md`` 的 R2/R3/R4/R6/R12/R13）：

* **一次操作一个事务** —— 交易、现金流水、审计事件要么全成，要么全不成。
* **一笔交易只产生一次现金变动** —— 流水表和交易表必须对得上。
* **账户间转账不是收入也不是支出** —— 家庭总资产不变。
* **分红是现金，不是本金** —— 持仓数量和成本都不动。
* **错了用冲正，不用删除** —— 原记录还在，只是状态变了。
* **冲正只撤一次** —— 原记录已经 REVERSED 时，冲正不能再撤一遍。
* **持仓是投影** —— 能从流水重建，也能和外部对账单核对。
* **资产和账户必须同一个家庭** —— 说人话，不只丢一句 FOREIGN KEY。

**如何运行**::

    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab.application.ledger import LedgerService  # noqa: E402
from vlab.core.errors import ValidationError  # noqa: E402
from vlab.domains.holdings.models import Holding  # noqa: E402
from vlab.domains.transactions.models import (  # noqa: E402
    STATUS_POSTED,
    STATUS_REVERSED,
    TX_BUY,
    TX_DEPOSIT,
    TX_DIVIDEND,
    TX_SELL,
    TX_TRANSFER,
    TX_ADJUSTMENT,
    Transaction,
)
from vlab.domains.wealth.rules import cash_balances, rebuild_holdings  # noqa: E402
from vlab.infrastructure.database import Database  # noqa: E402

D = Decimal


class LedgerTestCase(unittest.TestCase):
    """给每个测试一套干净的账本。"""

    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.db.migrate()
        self.ledger = LedgerService(self.db)
        self.hh = self.ledger.create_household("我的家")
        self.account = self.ledger.create_account(
            self.hh.id, "招行活期", "bank", "CNY"
        )
        self.category = self.ledger.categories.get_by_code("equity")
        self.asset = self.ledger.create_asset(
            self.hh.id,
            "沪深300ETF",
            "fund",
            "CNY",
            category_id=self.category.id,
            account_id=self.account.id,
            market_symbol="510300",
        )
        self.other_hh = self.ledger.create_household("别人家")
        self.other_account = self.ledger.create_account(
            self.other_hh.id, "别人的账户", "bank", "CNY"
        )

    def tearDown(self) -> None:
        self.db.close()

    # -- 造交易的小工具 --------------------------------------------------
    def tx(self, tx_id, tx_type, when, amount, **kwargs):
        return Transaction(
            id=tx_id,
            household_id=kwargs.pop("household_id", self.hh.id),
            asset_id=kwargs.pop("asset_id", self.asset.id),
            transaction_type=tx_type,
            transaction_date=when,
            valid_at=when,
            amount=D(amount),
            currency=kwargs.pop("currency", "CNY"),
            account_id=kwargs.pop("account_id", self.account.id),
            **kwargs
        )

    def deposit(self, tx_id="t-dep", amount="10000", when=date(2026, 1, 1)):
        return self.tx(tx_id, TX_DEPOSIT, when, amount)


class TestTheLedgerWrites(LedgerTestCase):
    def test_a_new_household_is_written_with_an_audit_trail(self):
        trail = self.ledger.audit_trail("household", self.hh.id)
        self.assertEqual(len(trail), 1)
        self.assertEqual(trail[0]["action"], "create")

    def test_every_write_leaves_an_audit_trail(self):
        self.ledger.record_transaction(self.deposit())
        trail = self.ledger.audit_trail("transaction", "t-dep")
        self.assertEqual(len(trail), 1)
        self.assertEqual(trail[0]["entity_type"], "transaction")
        self.assertIn("10000", trail[0]["after_data"])

    def test_an_asset_needs_its_account_to_be_in_the_same_household(self):
        with self.assertRaises(ValidationError) as ctx:
            self.ledger.create_asset(
                self.hh.id, "串台资产", "fund", "CNY", account_id=self.other_account.id
            )
        self.assertIn("不属于", str(ctx.exception))

    def test_an_account_of_another_household_cannot_take_a_transaction(self):
        bad = self.tx("t-x", TX_DEPOSIT, date(2026, 1, 1), "100", account_id=self.other_account.id)
        with self.assertRaises(ValidationError):
            self.ledger.record_transaction(bad)


class TestTheMoneyPath(LedgerTestCase):
    def test_a_buy_cuts_cash_and_adds_to_the_holding(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        self.assertEqual(self.ledger.cash_balances(self.hh.id), {"CNY": D("6000")})
        holdings = self.ledger.holdings(self.hh.id)
        self.assertEqual(len(holdings), 1)
        self.assertEqual(holdings[0].quantity, D("1000"))

    def test_a_sell_adds_cash_and_cuts_the_holding(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        self.ledger.record_transaction(
            self.tx("t-sell", TX_SELL, date(2026, 1, 3), "4500", quantity=D("200"), unit_price=D("4.5"))
        )
        self.assertEqual(self.ledger.cash_balances(self.hh.id), {"CNY": D("10500")})
        self.assertEqual(self.ledger.holdings(self.hh.id)[0].quantity, D("800"))

    def test_a_transfer_leaves_the_household_cash_unchanged(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-move", TX_TRANSFER, date(2026, 1, 2), "3000")
        )
        self.assertEqual(self.ledger.cash_balances(self.hh.id), {"CNY": D("10000")})

    def test_a_transfer_makes_no_cash_flow(self):
        """转账在账户之间搬 —— 家庭现金净额为零，不该在流水表里多一条。"""
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-move", TX_TRANSFER, date(2026, 1, 2), "3000")
        )
        flows = self.ledger.cash_flow_rows.list_by_household(self.hh.id)
        self.assertEqual([f.flow_type for f in flows], ["INCOME"])

    def test_a_dividend_counts_as_cash_not_principal(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        self.ledger.record_transaction(
            self.tx("t-div", TX_DIVIDEND, date(2026, 1, 3), "100")
        )
        self.assertEqual(self.ledger.cash_balances(self.hh.id), {"CNY": D("6100")})
        holding = self.ledger.holdings(self.hh.id)[0]
        self.assertEqual(holding.quantity, D("1000"))
        self.assertEqual(holding.average_cost, D("4"))

    def test_one_transaction_makes_exactly_one_cash_flow(self):
        self.ledger.record_transaction(self.deposit())
        flows = self.ledger.cash_flow_rows.list_by_household(self.hh.id)
        self.assertEqual(len(flows), 1)
        self.assertEqual(flows[0].source_reference, "t-dep")

    def test_the_cash_flow_table_agrees_with_the_transactions(self):
        """流水表和交易表必须算出同一个现金 —— 否则就是重复计账或漏记。"""
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        self.ledger.record_transaction(
            self.tx("t-div", TX_DIVIDEND, date(2026, 1, 3), "100")
        )
        report = self.ledger.verify_cash_consistency(self.hh.id)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["differences"], {})

    def test_recording_the_same_transaction_twice_does_not_double_count(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(self.deposit())
        self.assertEqual(self.ledger.cash_balances(self.hh.id), {"CNY": D("10000")})
        self.assertEqual(len(self.ledger.cash_flow_rows.list_by_household(self.hh.id)), 1)


class TestTheReversal(LedgerTestCase):
    def test_reversing_a_buy_gives_the_cash_back(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        self.ledger.reverse_transaction("t-buy", reason="记错了")
        self.assertEqual(self.ledger.cash_balances(self.hh.id), {"CNY": D("10000")})
        self.assertEqual(self.ledger.holdings(self.hh.id), [])

    def test_a_reversed_transaction_is_not_deleted(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        self.ledger.reverse_transaction("t-buy", reason="记错了")
        original = self.ledger.transactions.get("t-buy")
        self.assertIsNotNone(original)
        self.assertEqual(original.status, STATUS_REVERSED)

    def test_a_reversal_is_audited(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        reversal = self.ledger.reverse_transaction("t-buy", reason="记错了")
        trail = self.ledger.audit_trail("transaction", reversal.id)
        self.assertEqual(trail[0]["action"], "reverse")
        self.assertEqual(trail[0]["reason"], "记错了")

    def test_reversing_twice_is_refused(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.reverse_transaction("t-dep", reason="第一次")
        with self.assertRaises(ValidationError):
            self.ledger.reverse_transaction("t-dep", reason="第二次")

    def test_the_cash_flow_table_agrees_after_a_reversal(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        self.ledger.reverse_transaction("t-buy")
        report = self.ledger.verify_cash_consistency(self.hh.id)
        self.assertTrue(report["ok"], report)


class TestTheReversalOnlyUndoesOnce(LedgerTestCase):
    """原记录已经 REVERSED 时，冲正**不能再撤一遍**。

    这是这一轮修掉的真缺陷：冲正会撤一次原交易，如果原记录自己已经是
    REVERSED（当初就没生效），再撤一次就是凭空多还一笔钱、凭空多减一份持仓。
    """

    def _tx(self, tx_id, tx_type, when, amount, status=STATUS_POSTED, **kwargs):
        return Transaction(
            id=tx_id,
            household_id=self.hh.id,
            asset_id=self.asset.id,
            transaction_type=tx_type,
            transaction_date=when,
            valid_at=when,
            amount=D(amount),
            currency="CNY",
            account_id=self.account.id,
            status=status,
            **kwargs
        )

    def test_cash_balances_undo_the_original_when_both_are_posted(self):
        txs = [
            self._tx("t1", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4")),
            self._tx("t2", TX_ADJUSTMENT, date(2026, 1, 3), "4000", reverses_id="t1"),
        ]
        self.assertEqual(cash_balances(txs), {"CNY": D("0")})

    def test_cash_balances_do_not_undo_twice_when_the_original_is_already_reversed(self):
        txs = [
            self._tx("t1", TX_BUY, date(2026, 1, 2), "4000", status=STATUS_REVERSED,
                     quantity=D("1000"), unit_price=D("4")),
            self._tx("t2", TX_ADJUSTMENT, date(2026, 1, 3), "4000", reverses_id="t1"),
        ]
        # 原记录当初就没生效 → 现金从来没有少过 → 冲正也不该把现金变多。
        self.assertEqual(cash_balances(txs).get("CNY", D("0")), D("0"))

    def test_rebuild_holdings_does_not_subtract_the_position_twice(self):
        txs = [
            self._tx("t1", TX_BUY, date(2026, 1, 2), "4000", status=STATUS_REVERSED,
                     quantity=D("1000"), unit_price=D("4")),
            self._tx("t2", TX_ADJUSTMENT, date(2026, 1, 3), "4000", reverses_id="t1"),
        ]
        states = rebuild_holdings(txs)
        key = (self.asset.id, self.account.id)
        qty = states[key].quantity if key in states else D("0")
        self.assertEqual(qty, D("0"))

    def test_the_ledger_path_agrees_with_the_domain_rules(self):
        """服务层把原记录置 REVERSED，领域层就**不能**再撤一次。"""
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        self.ledger.reverse_transaction("t-buy")
        txs = self.ledger.transactions.list_by_household(self.hh.id)
        self.assertEqual(cash_balances(txs), {"CNY": D("10000")})
        states = rebuild_holdings(txs, household_id=self.hh.id)
        self.assertEqual(states[(self.asset.id, self.account.id)].quantity, D("0"))


class TestTheProjection(LedgerTestCase):
    def test_the_projection_can_be_rebuilt_from_the_transactions(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        states = self.ledger.rebuild_holdings(self.hh.id)
        key = (self.asset.id, self.account.id)
        self.assertEqual(states[key].quantity, D("1000"))
        self.assertEqual(self.ledger.holdings(self.hh.id)[0].quantity, D("1000"))

    def test_rebuilding_twice_gives_the_same_numbers(self):
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        first = self.ledger.rebuild_holdings(self.hh.id)
        second = self.ledger.rebuild_holdings(self.hh.id)
        self.assertEqual(
            {k: v.quantity for k, v in first.items()},
            {k: v.quantity for k, v in second.items()},
        )

    def test_a_mismatch_with_the_statement_is_reported(self):
        """对不上要说出来 —— 不能默默相信投影。"""
        self.ledger.record_transaction(self.deposit())
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        expected = [
            Holding(
                id="ext",
                household_id=self.hh.id,
                asset_id=self.asset.id,
                account_id=self.account.id,
                quantity=D("980"),
                currency="CNY",
            )
        ]
        gaps = self.ledger.reconcile_holdings(self.hh.id, expected)
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0].difference, D("20"))

    def test_a_backdated_transaction_does_not_roll_the_projection_back(self):
        """补录一笔更早的流水，投影仍然是"现在"的样子，不能退回去。"""
        self.ledger.record_transaction(
            self.tx("t-late", TX_BUY, date(2026, 1, 5), "2000", quantity=D("500"), unit_price=D("4"))
        )
        self.ledger.record_transaction(
            self.tx("t-early", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        holdings = self.ledger.holdings(self.hh.id)
        self.assertEqual(len(holdings), 1)
        self.assertEqual(holdings[0].quantity, D("1500"))
        self.assertEqual(holdings[0].as_of_date, date(2026, 1, 5))

    def test_later_transactions_do_not_change_an_earlier_projection(self):
        """INV-01 账本侧：追加新流水不能改写之前的持仓投影。"""
        self.ledger.record_transaction(
            self.tx("t-buy", TX_BUY, date(2026, 1, 2), "4000", quantity=D("1000"), unit_price=D("4"))
        )
        before = self.ledger.rebuild_holdings(self.hh.id, as_of_date=date(2026, 1, 2))
        self.ledger.record_transaction(
            self.tx("t-later", TX_BUY, date(2026, 1, 10), "800", quantity=D("200"), unit_price=D("4"))
        )
        after = self.ledger.rebuild_holdings(self.hh.id, as_of_date=date(2026, 1, 2))
        key = (self.asset.id, self.account.id)
        self.assertEqual(before[key].quantity, after[key].quantity)
        self.assertEqual(after[key].quantity, D("1000"))


if __name__ == "__main__":
    unittest.main()
