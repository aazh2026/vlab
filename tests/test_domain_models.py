# -*- coding: utf-8 -*-
"""财富领域模型：账户、资产、交易、负债、估值、持仓投影。

这一组测试钉住 V1.0 的**账本纪律**（见 ``docs/domain/DOMAIN_MODEL.md``）：

* 持仓是**投影** —— 由交易流水重算得出，不是另一套记账。
* 交易**不能物理删除**，错误交易用冲正处理。
* 账户间转账**不是收入也不是支出** —— 家庭总资产不变。
* 自动估值**不能覆盖**用户人工估值。
* 缺失的估值必须**可见**，不能悄悄按 0 计入。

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

from vlab.core.errors import ValidationError  # noqa: E402
from vlab.domains.accounts.models import (  # noqa: E402
    Account,
    STATUS_ACTIVE,
    STATUS_ARCHIVED,
)
from vlab.domains.assets.models import (  # noqa: E402
    VALUATION_MANUAL,
    VALUATION_MARKET,
    Asset,
    AssetCategory,
    FinancialInstrument,
)
from vlab.domains.holdings.models import Holding  # noqa: E402
from vlab.domains.liabilities.models import (  # noqa: E402
    REPAYMENT_ANNUITY,
    Liability,
    LiabilitySnapshot,
    amortization_schedule,
    monthly_payment,
)
from vlab.domains.transactions.models import (  # noqa: E402
    STATUS_REVERSED,
    TX_ADJUSTMENT,
    TX_BUY,
    TX_DEPOSIT,
    TX_DIVIDEND,
    TX_FEE,
    TX_SELL,
    TX_SPLIT,
    TX_TRANSFER,
    TX_WITHDRAW,
    CashFlow,
    Transaction,
)
from vlab.domains.valuation.models import (  # noqa: E402
    VALUATION_METHOD_MANUAL,
    VALUATION_METHOD_MARKET,
    VALUATION_METHOD_MODEL,
    DataSource,
    MarketQuote,
    Valuation,
    select_valuation,
)
from vlab.domains.wealth.models import (  # noqa: E402
    REASON_NO_VALUATION,
    AssetLine,
    BalanceSheet,
    Household,
    LiabilityLine,
    UnvaluedItem,
    WealthSnapshot,
)
from vlab.domains.wealth.rules import (  # noqa: E402
    cash_balances,
    detect_reconciliation_gaps,
    rebuild_holdings,
)

HH = "hh-1"
D = Decimal


def _tx(tx_id, tx_type, day, amount, **kw):
    return Transaction(
        id=tx_id,
        household_id=HH,
        asset_id=kw.pop("asset_id", "asset-1"),
        transaction_type=tx_type,
        transaction_date=date(2025, 1, day),
        valid_at=date(2025, 1, day),
        amount=D(amount),
        currency=kw.pop("currency", "CNY"),
        account_id=kw.pop("account_id", "acct-1"),
        **kw
    )


class TestAccountIsAnOrganiserNotAnOwner(unittest.TestCase):
    def test_currency_is_normalized(self):
        a = Account(id="a", household_id=HH, name="招行", account_type="bank", currency="cny")
        self.assertEqual(a.currency, "CNY")

    def test_unknown_account_type_is_rejected(self):
        with self.assertRaises(ValidationError):
            Account(id="a", household_id=HH, name="x", account_type="crypto", currency="CNY")

    def test_archiving_keeps_the_record(self):
        a = Account(id="a", household_id=HH, name="招行", account_type="bank", currency="CNY")
        archived = a.archive()
        self.assertEqual(archived.status, STATUS_ARCHIVED)
        self.assertEqual(archived.name, "招行")
        self.assertEqual(archived.id, "a")
        self.assertEqual(a.status, STATUS_ACTIVE)


class TestAssetAndInstrumentAreDifferentThings(unittest.TestCase):
    def test_instrument_needs_a_known_market(self):
        with self.assertRaises(ValidationError):
            FinancialInstrument(id="i1", symbol="sh510300", market="jp", currency="CNY")

    def test_instrument_currency_is_normalized(self):
        i = FinancialInstrument(id="i1", symbol="sh510300", market="cn", currency="cny")
        self.assertEqual(i.currency, "CNY")

    def test_ownership_ratio_must_be_positive(self):
        with self.assertRaises(ValidationError):
            Asset(
                id="a1",
                household_id=HH,
                name="沪深300",
                asset_type="equity",
                currency="CNY",
                ownership_ratio=D(0),
            )

    def test_unknown_valuation_method_is_rejected(self):
        with self.assertRaises(ValidationError):
            Asset(
                id="a1",
                household_id=HH,
                name="x",
                asset_type="equity",
                currency="CNY",
                valuation_method="GUESS",
            )

    def test_archiving_keeps_the_history_fields(self):
        a = Asset(
            id="a1",
            household_id=HH,
            name="沪深300",
            asset_type="equity",
            currency="CNY",
            instrument_id="i1",
            valuation_method=VALUATION_MARKET,
        )
        archived = a.archive()
        self.assertEqual(archived.instrument_id, "i1")
        self.assertEqual(archived.valuation_method, VALUATION_MARKET)
        self.assertFalse(archived.is_active)

    def test_category_needs_a_class(self):
        with self.assertRaises(ValidationError):
            AssetCategory(id="c1", code="EQ", name="股票", asset_class="")


class TestTransactionDirections(unittest.TestCase):
    def test_buy_increases_quantity_and_costs_cash(self):
        t = _tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4))
        self.assertEqual(t.quantity_delta, D(1000))
        self.assertEqual(t.cash_delta, D(-4000))

    def test_sell_decreases_quantity_and_brings_cash(self):
        t = _tx("t2", TX_SELL, 20, "900", quantity=D(200), unit_price=D(4.5))
        self.assertEqual(t.quantity_delta, D(-200))
        self.assertEqual(t.cash_delta, D(900))

    def test_dividend_adds_cash_but_not_quantity(self):
        t = _tx("t3", TX_DIVIDEND, 15, "100")
        self.assertEqual(t.quantity_delta, D(0))
        self.assertEqual(t.cash_delta, D(100))

    def test_fee_costs_cash(self):
        t = _tx("t4", TX_FEE, 16, "5")
        self.assertEqual(t.cash_delta, D(-5))

    def test_transfer_does_not_move_household_cash(self):
        """账户间转账既不是收入也不是支出。"""
        t = _tx("t5", TX_TRANSFER, 17, "1000")
        self.assertEqual(t.cash_delta, D(0))
        self.assertEqual(t.quantity_delta, D(0))

    def test_deposit_and_withdraw(self):
        self.assertEqual(_tx("t6", TX_DEPOSIT, 1, "100").cash_delta, D(100))
        self.assertEqual(_tx("t7", TX_WITHDRAW, 2, "100").cash_delta, D(-100))

    def test_a_buy_without_quantity_is_rejected(self):
        with self.assertRaises(ValidationError):
            _tx("t8", TX_BUY, 10, "4000")

    def test_a_split_without_ratio_is_rejected(self):
        with self.assertRaises(ValidationError):
            _tx("t9", TX_SPLIT, 10, "0")

    def test_a_split_with_ratio_is_accepted(self):
        t = _tx("t10", TX_SPLIT, 10, "0", split_ratio=D(2))
        self.assertEqual(t.split_ratio, D(2))

    def test_a_transaction_cannot_reverse_itself(self):
        with self.assertRaises(ValidationError):
            _tx("t11", TX_ADJUSTMENT, 10, "0", reverses_id="t11")

    def test_a_reversed_transaction_has_no_effect(self):
        t = _tx("t12", TX_BUY, 10, "4000", quantity=D(1000), status=STATUS_REVERSED)
        self.assertEqual(t.quantity_delta, D(0))
        self.assertEqual(t.cash_delta, D(0))


class TestCashFlowIsASeparateThing(unittest.TestCase):
    def test_unknown_flow_type_is_rejected(self):
        with self.assertRaises(ValidationError):
            CashFlow(
                id="f1",
                household_id=HH,
                flow_type="MYSTERY",
                flow_date=date(2025, 1, 1),
                valid_at=date(2025, 1, 1),
                amount=D(100),
                currency="CNY",
            )

    def test_a_flow_can_point_back_at_its_transaction(self):
        f = CashFlow(
            id="f1",
            household_id=HH,
            flow_type="DIVIDEND",
            flow_date=date(2025, 1, 1),
            valid_at=date(2025, 1, 1),
            amount=D(100),
            currency="CNY",
            source_type="transaction",
            source_reference="t3",
        )
        self.assertEqual(f.source_reference, "t3")


class TestHoldingsAreAProjection(unittest.TestCase):
    """持仓由流水重算 —— 事实来源永远是流水。"""

    def test_a_buy_shows_up_as_a_holding(self):
        txs = [_tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4))]
        states = rebuild_holdings(txs)
        state = states[("asset-1", "acct-1")]
        self.assertEqual(state.quantity, D(1000))
        self.assertEqual(state.average_cost, D(4))
        self.assertEqual(state.cost_basis, D(4000))

    def test_a_sell_reduces_the_holding_and_records_realized_pnl(self):
        txs = [
            _tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4)),
            _tx("t2", TX_SELL, 20, "900", quantity=D(200), unit_price=D(4.5)),
        ]
        state = rebuild_holdings(txs)[("asset-1", "acct-1")]
        self.assertEqual(state.quantity, D(800))
        self.assertEqual(state.cost_basis, D(3200))
        self.assertEqual(state.realized_pnl, D(100))

    def test_selling_more_than_held_is_an_error_not_a_silent_negative(self):
        txs = [
            _tx("t1", TX_BUY, 10, "4000", quantity=D(100), unit_price=D(4)),
            _tx("t2", TX_SELL, 20, "900", quantity=D(200), unit_price=D(4.5)),
        ]
        with self.assertRaises(ValidationError):
            rebuild_holdings(txs)

    def test_a_split_doubles_the_quantity_and_halves_the_cost_per_share(self):
        """1:2 拆股：数量翻倍、每股成本减半，**总成本不变**。"""
        txs = [
            _tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4)),
            _tx("t2", TX_SPLIT, 15, "0", split_ratio=D(2)),
        ]
        state = rebuild_holdings(txs)[("asset-1", "acct-1")]
        self.assertEqual(state.quantity, D(2000))
        self.assertEqual(state.average_cost, D(2))
        self.assertEqual(state.cost_basis, D(4000))

    def test_order_does_not_matter(self):
        a = _tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4))
        b = _tx("t2", TX_SELL, 20, "900", quantity=D(200), unit_price=D(4.5))
        first = rebuild_holdings([a, b])[("asset-1", "acct-1")]
        second = rebuild_holdings([b, a])[("asset-1", "acct-1")]
        self.assertEqual(first.quantity, second.quantity)
        self.assertEqual(first.realized_pnl, second.realized_pnl)

    def test_a_reversal_undoes_the_original_buy(self):
        txs = [
            _tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4)),
            _tx("t2", TX_ADJUSTMENT, 12, "4000", reverses_id="t1"),
        ]
        state = rebuild_holdings(txs)[("asset-1", "acct-1")]
        self.assertEqual(state.quantity, D(0))

    def test_a_reversal_before_the_original_is_rejected(self):
        """冲正一条还没发生的交易 —— 无从谈起，直接报错。"""
        txs = [
            _tx("t2", TX_ADJUSTMENT, 9, "4000", reverses_id="t1"),
            _tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4)),
        ]
        with self.assertRaises(ValidationError):
            rebuild_holdings(txs)

    def test_a_reversal_pointing_at_nothing_is_rejected(self):
        txs = [_tx("t2", TX_ADJUSTMENT, 12, "4000", reverses_id="ghost")]
        with self.assertRaises(ValidationError):
            rebuild_holdings(txs)

    def test_rebuild_rejects_a_transaction_from_another_household(self):
        txs = [_tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4))]
        with self.assertRaises(ValidationError):
            rebuild_holdings(txs, household_id="hh-other")

    def test_dividends_do_not_change_the_holding(self):
        txs = [
            _tx("t1", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4)),
            _tx("t2", TX_DIVIDEND, 15, "100"),
        ]
        state = rebuild_holdings(txs)[("asset-1", "acct-1")]
        self.assertEqual(state.quantity, D(1000))
        self.assertEqual(state.average_cost, D(4))


class TestCashBalances(unittest.TestCase):
    def test_cash_moves_with_buys_sells_and_dividends(self):
        txs = [
            _tx("t1", TX_DEPOSIT, 1, "10000"),
            _tx("t2", TX_BUY, 10, "4000", quantity=D(1000), unit_price=D(4)),
            _tx("t3", TX_DIVIDEND, 15, "100"),
        ]
        self.assertEqual(cash_balances(txs), {"CNY": D(6100)})

    def test_currencies_are_kept_apart(self):
        txs = [
            _tx("t1", TX_DEPOSIT, 1, "10000"),
            _tx("t2", TX_DEPOSIT, 2, "500", currency="USD"),
        ]
        balances = cash_balances(txs)
        self.assertEqual(balances["CNY"], D(10000))
        self.assertEqual(balances["USD"], D(500))

    def test_a_transfer_leaves_the_household_cash_unchanged(self):
        txs = [
            _tx("t1", TX_DEPOSIT, 1, "10000"),
            _tx("t2", TX_TRANSFER, 10, "3000", account_id="acct-2"),
        ]
        self.assertEqual(cash_balances(txs), {"CNY": D(10000)})


class TestReconciliation(unittest.TestCase):
    """对不上要说出来 —— 不能默默相信投影。"""

    def test_a_difference_is_reported(self):
        projected = [
            Holding(id="h1", household_id=HH, asset_id="a1", account_id="acct-1",
                    quantity=D(1500), currency="CNY")
        ]
        expected = [
            Holding(id="h1", household_id=HH, asset_id="a1", account_id="acct-1",
                    quantity=D(1480), currency="CNY")
        ]
        gaps = detect_reconciliation_gaps(projected, expected)
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0].difference, D(20))

    def test_matching_holdings_report_nothing(self):
        h = Holding(id="h1", household_id=HH, asset_id="a1", account_id="acct-1",
                    quantity=D(1500), currency="CNY")
        self.assertEqual(detect_reconciliation_gaps([h], [h]), [])

    def test_a_missing_line_on_one_side_is_a_gap(self):
        only_projected = Holding(
            id="h1", household_id=HH, asset_id="a1", account_id="acct-1",
            quantity=D(1500), currency="CNY",
        )
        gaps = detect_reconciliation_gaps([only_projected], [])
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0].difference, D(1500))


class TestValuationSelection(unittest.TestCase):
    """自动估值不能盖掉人工估值。"""

    def _manual(self, day=10):
        return Valuation(
            id="v-manual",
            asset_id="a1",
            valuation_date=date(2025, 1, day),
            amount=D("8000000"),
            currency="CNY",
            method=VALUATION_METHOD_MANUAL,
        )

    def _market(self, day=12):
        return Valuation(
            id="v-market",
            asset_id="a1",
            valuation_date=date(2025, 1, day),
            amount=D("8100000"),
            currency="CNY",
            method=VALUATION_METHOD_MARKET,
        )

    def test_manual_wins_even_when_the_market_quote_is_newer(self):
        chosen = select_valuation([self._market(), self._manual()])
        self.assertEqual(chosen.id, "v-manual")

    def test_the_latest_valuation_of_the_same_method_wins(self):
        older = self._market(day=12)
        newer = Valuation(
            id="v-market-2",
            asset_id="a1",
            valuation_date=date(2025, 2, 1),
            amount=D("8200000"),
            currency="CNY",
            method=VALUATION_METHOD_MARKET,
        )
        chosen = select_valuation([older, newer])
        self.assertEqual(chosen.id, "v-market-2")

    def test_no_candidates_means_none_not_zero(self):
        self.assertIsNone(select_valuation([]))

    def test_model_valuation_is_the_last_resort(self):
        model = Valuation(
            id="v-model",
            asset_id="a1",
            valuation_date=date(2025, 1, 10),
            amount=D("7900000"),
            currency="CNY",
            method=VALUATION_METHOD_MODEL,
        )
        chosen = select_valuation([model])
        self.assertEqual(chosen.id, "v-model")

    def test_a_bad_quote_price_is_rejected(self):
        with self.assertRaises(ValidationError):
            MarketQuote(
                id="q1",
                instrument_id="i1",
                source_id="s1",
                quote_date=date(2025, 1, 10),
                price=D(0),
                currency="CNY",
            )

    def test_a_quote_keeps_its_provenance(self):
        q = MarketQuote(
            id="q1",
            instrument_id="i1",
            source_id="s1",
            quote_date=date(2025, 1, 10),
            price=D("4.5"),
            currency="CNY",
            provenance="proxy",
        )
        self.assertEqual(q.provenance, "proxy")

    def test_a_data_source_needs_a_name(self):
        with self.assertRaises(ValidationError):
            DataSource(id="s1", name="", provider_type="exchange")


class TestLiabilityMath(unittest.TestCase):
    """等额本息用 Decimal 算，不许浮点尾差。"""

    def test_annuity_payment_matches_the_textbook_number(self):
        """100 万、年利率 4.9%、360 期 → 5307.27 元/月。"""
        pay = monthly_payment(D("1000000"), D("0.049"), 360)
        self.assertEqual(pay.quantize(D("0.01")), D("5307.27"))

    def test_zero_interest_falls_back_to_equal_principal(self):
        self.assertEqual(monthly_payment(D("120000"), D(0), 12), D(10000))

    def test_the_schedule_pays_the_principal_down_to_zero(self):
        rows = amortization_schedule(D("1000000"), D("0.049"), 360)
        self.assertEqual(len(rows), 360)
        self.assertEqual(rows[-1].balance, D(0))
        principal_paid = sum(r.principal for r in rows)
        self.assertEqual(principal_paid, D("1000000"))

    def test_interest_and_principal_add_up_to_the_payment(self):
        rows = amortization_schedule(D("1000000"), D("0.049"), 12)
        for r in rows:
            self.assertEqual(r.interest + r.principal, r.payment)

    def test_a_liability_cannot_owe_more_than_it_started_with(self):
        with self.assertRaises(ValidationError):
            Liability(
                id="l1",
                household_id=HH,
                name="房贷",
                liability_type="mortgage",
                currency="CNY",
                original_principal=D("2000000"),
                outstanding_principal=D("2500000"),
            )

    def test_the_interest_rate_must_be_a_rate(self):
        with self.assertRaises(ValidationError):
            Liability(
                id="l1",
                household_id=HH,
                name="房贷",
                liability_type="mortgage",
                currency="CNY",
                original_principal=D("2000000"),
                outstanding_principal=D("2000000"),
                interest_rate=D(1.2),
            )

    def test_adding_the_share_did_not_move_the_other_fields(self):
        """加份额不能挪动其它字段的**位置参数**顺序。

        ``Liability`` 以前第 8 个位置参数是 ``interest_rate``。
        如果新字段插在中间，``Liability(..., 0.049)`` 就会被当成份额 ——
        而 0.049 > 0，校验还过得去，净资产就悄悄错了。
        所以份额加在字段末尾，这里钉住这个约定。
        """
        liab = Liability(
            "l1", HH, "房贷", "mortgage", "CNY",
            D("2000000"), D("2000000"), D("0.049"),
        )
        self.assertEqual(liab.interest_rate, D("0.049"))
        self.assertEqual(liab.ownership_ratio, D(1))
        self.assertEqual(liab.repayment_method, None)
        self.assertEqual(liab.account_id, None)

    def test_a_snapshot_records_where_the_balance_came_from(self):
        s = LiabilitySnapshot(
            id="ls1",
            liability_id="l1",
            as_of_date=date(2025, 1, 31),
            outstanding_principal=D("1990000"),
            currency="CNY",
            source="actual",
        )
        self.assertEqual(s.source, "actual")

    def test_the_annuity_method_name_is_the_one_we_use(self):
        self.assertEqual(REPAYMENT_ANNUITY, "annuity")


class TestTheWealthView(unittest.TestCase):
    """缺失必须可见：没估值的项要单独列出来。"""

    def test_changing_the_base_currency_keeps_the_amounts(self):
        h = Household(id=HH, name="我", base_currency="CNY")
        h2 = h.with_base_currency("USD")
        self.assertEqual(h2.base_currency, "USD")
        self.assertEqual(h2.name, "我")

    def test_an_unvalued_asset_is_not_silently_zero(self):
        sheet = BalanceSheet(
            as_of_date=date(2025, 1, 31),
            base_currency="CNY",
            asset_lines=[
                AssetLine(
                    asset_id="a1",
                    name="房产 A",
                    currency="CNY",
                    amount=D("8000000"),
                    base_amount=None,
                )
            ],
            total_assets=D(0),
            total_liabilities=D(0),
            net_worth=D(0),
            unvalued=[
                UnvaluedItem(
                    subject_type="asset",
                    subject_id="a1",
                    name="房产 A",
                    currency="CNY",
                    reason=REASON_NO_VALUATION,
                )
            ],
        )
        self.assertTrue(sheet.has_unvalued)
        self.assertEqual(sheet.total_assets, D(0))
        self.assertEqual(sheet.unvalued[0].reason, REASON_NO_VALUATION)

    def test_a_liability_line_knows_whether_it_was_converted(self):
        line = LiabilityLine(
            liability_id="l1",
            name="房贷",
            currency="CNY",
            amount=D("2000000"),
            base_amount=D("2000000"),
        )
        self.assertTrue(line.is_valued)

    def test_a_snapshot_keeps_the_input_revision_and_the_calculation_version(self):
        snap = WealthSnapshot(
            id="ws1",
            household_id=HH,
            as_of_date=date(2025, 1, 31),
            base_currency="CNY",
            total_assets=D("8870000"),
            total_liabilities=D("2000000"),
            net_worth=D("6870000"),
            data_revision="rev-1",
            calculation_version="vlab-wealth-1",
        )
        self.assertEqual(snap.net_worth, D("6870000"))
        self.assertEqual(snap.calculation_version, "vlab-wealth-1")

    def test_a_snapshot_needs_both_version_strings(self):
        with self.assertRaises(ValidationError):
            WealthSnapshot(
                id="ws1",
                household_id=HH,
                as_of_date=date(2025, 1, 31),
                base_currency="CNY",
                total_assets=D(0),
                total_liabilities=D(0),
                net_worth=D(0),
                data_revision="",
                calculation_version="v1",
            )


if __name__ == "__main__":
    unittest.main()
