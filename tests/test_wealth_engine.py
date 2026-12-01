# -*- coding: utf-8 -*-
"""账本侧确定性净资产引擎（Phase 5d）。

Phase 5 的最后一件：把"净资产"从**文档里的公式**变成**代码里的函数**。

这一组测试钉住四件事：

* **Golden 基准** —— 规格书 §7.1 那组数据，净资产由输入推导出来
  （规格书里写的合计曾经算错了 210,000，见
  ``docs/prd/V1_PRD.md`` §7.1 的更正说明；测试里同时钉住更正后的数字）。
* **缺就是缺** —— 没有估值、没有汇率，列进"未完成估值"清单，
  **不填零**；房产与房贷不许重复计入。
* **双时间轴** —— "当时看到的"和"今天重算的"是两个数，差多少能算出来。
* **归因** —— 净资产的变化 = 市场变动 + 外部现金流 + 残差，
  买卖本身不计成市场变动。

**不依赖本地行情缓存**，也不依赖真实数据库文件。
"""
import json
import os
import sys
import unittest
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab.application.ledger import LedgerService  # noqa: E402
from vlab.application.wealth import WealthService, balance_sheet_payload  # noqa: E402
from vlab.core.currency import FxRate  # noqa: E402
from vlab.core.errors import ValidationError  # noqa: E402
from vlab.domains.liabilities.models import Liability, LiabilitySnapshot  # noqa: E402
from vlab.domains.transactions.models import (  # noqa: E402
    TX_BUY,
    TX_DEPOSIT,
    TX_TRANSFER,
    Transaction,
)
from vlab.domains.valuation.models import (  # noqa: E402
    VALUATION_METHOD_MANUAL,
    VALUATION_METHOD_MARKET,
    DataSource,
    Valuation,
)
from vlab.domains.wealth.attribution import (  # noqa: E402
    ExternalFlow,
    PositionMark,
    attribute,
)
from vlab.domains.wealth.timeline import (  # noqa: E402
    HistoricalFact,
    compare_views,
    select_fact,
)
from vlab.domains.wealth.valuation import (  # noqa: E402
    AMOUNT_BASIS_GROSS,
    AMOUNT_BASIS_NET,
    AssetPosition,
    CashBalance,
    LiabilityBalance,
    ValuationInput,
    compute_balance_sheet,
)
from vlab.infrastructure.database import Database  # noqa: E402
from vlab.infrastructure.database.repositories.market import (  # noqa: E402
    DataSourceRepository,
)
from vlab.engine import backtest, const_weights  # noqa: E402

D = Decimal
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Fx:
    """一个只认"1 单位 base = rate 单位 quote"的汇率表。"""

    def __init__(self, pairs):
        # pairs: {(base, quote): (rate, rate_date)}
        self.pairs = pairs

    def lookup(self, base, quote, as_of):
        if base == quote:
            return None
        hit = self.pairs.get((base, quote))
        if hit is None:
            return None
        rate, rate_date = hit
        return _FxHit(rate, rate_date)

    def rate(self, base, quote, as_of):
        hit = self.lookup(base, quote, as_of)
        return None if hit is None else hit.rate


class _FxHit:
    def __init__(self, rate, rate_date):
        self.rate = rate
        self.rate_date = rate_date
        self.source_id = "fixture"


# ---------------------------------------------------------------- Golden


class TestTheGoldenBaseline(unittest.TestCase):
    """规格书 §7.1 的那组数据。"""

    def _input(self):
        return ValuationInput(
            as_of_date=date(2026, 1, 5),
            base_currency="CNY",
            cash=(CashBalance(currency="CNY", amount=D("500000")),),
            assets=(
                AssetPosition(
                    asset_id="asset-us-etf",
                    name="美股 ETF",
                    currency="USD",
                    amount=D("10000"),       # 100 股 × 100 美元
                    quantity=D("100"),
                ),
                AssetPosition(
                    asset_id="asset-hk-stock",
                    name="港股",
                    currency="HKD",
                    amount=D("100000"),      # 2,000 股 × 50 港币
                    quantity=D("2000"),
                ),
                AssetPosition(
                    asset_id="asset-house",
                    name="上海房产",
                    currency="CNY",
                    amount=D("8000000"),
                ),
            ),
            liabilities=(
                LiabilityBalance(
                    liability_id="liab-mortgage",
                    name="房贷",
                    currency="CNY",
                    amount=D("2000000"),
                ),
            ),
            fx=_Fx({("USD", "CNY"): (D("7.0"), date(2026, 1, 5)),
                    ("HKD", "CNY"): (D("0.9"), date(2026, 1, 5))}),
        )

    def test_the_net_worth_is_derived_from_the_inputs(self):
        sheet = compute_balance_sheet(self._input())
        # 由输入推导，不用抄中间结果：
        expected_assets = (
            D("500000")
            + D("100") * D("100") * D("7.0")
            + D("2000") * D("50") * D("0.9")
            + D("8000000")
        )
        self.assertEqual(sheet.total_assets, expected_assets)
        self.assertEqual(sheet.total_liabilities, D("2000000"))
        self.assertEqual(sheet.net_worth, expected_assets - D("2000000"))
        self.assertEqual(sheet.net_worth, D("6660000"))

    def test_the_totals_are_the_sum_of_the_lines(self):
        sheet = compute_balance_sheet(self._input())
        self.assertEqual(
            sheet.total_assets, sum((line.base_amount for line in sheet.asset_lines), D(0))
        )
        self.assertEqual(
            sheet.total_liabilities,
            sum((line.base_amount for line in sheet.liability_lines), D(0)),
        )

    def test_every_line_says_which_rate_it_used(self):
        sheet = compute_balance_sheet(self._input())
        by_id = {line.asset_id: line for line in sheet.asset_lines}
        etf = by_id["asset-us-etf"]
        self.assertEqual(etf.base_amount, D("10000") * D("7.0"))
        self.assertEqual(etf.fx_rate, D("7.0"))
        self.assertEqual(etf.fx_rate_date, date(2026, 1, 5))
        hk = by_id["asset-hk-stock"]
        self.assertEqual(hk.base_amount, D("100000") * D("0.9"))
        house = by_id["asset-house"]
        self.assertEqual(house.base_amount, D("8000000"))
        self.assertEqual(house.fx_rate, D(1))          # 本位币不查汇率
        self.assertEqual(house.fx_rate_date, date(2026, 1, 5))

    def test_the_cash_is_part_of_the_assets(self):
        sheet = compute_balance_sheet(self._input())
        cash_lines = [line for line in sheet.asset_lines if line.asset_id.startswith("cash:")]
        self.assertEqual(len(cash_lines), 1)
        self.assertEqual(cash_lines[0].base_amount, D("500000"))

    def test_the_specification_number_was_arithmetically_wrong(self):
        """规格书原来的合计是错的 —— 钉住更正后的数字。

        规格书 §7.1 给的输入是：现金 500,000 + 美股 100×100×7 + 港股
        2,000×50×0.9 + 房产 8,000,000 = **8,660,000**，
        原文却写成了 8,870,000，净资产写成 6,870,000 —— **多了 210,000**。
        输入是原始数据，合计是推导出来的，所以以输入为准。
        """
        sheet = compute_balance_sheet(self._input())
        self.assertNotEqual(sheet.total_assets, D("8870000"))
        self.assertNotEqual(sheet.net_worth, D("6870000"))
        self.assertEqual(sheet.net_worth, D("6660000"))

    def test_the_documents_carry_the_corrected_number(self):
        for rel in ("docs/prd/V1_PRD.md", "docs/methodology/NET_WORTH_CALCULATION.md"):
            path = os.path.join(REPO, rel)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("6,660,000", text, "%s 里没有更正后的数字" % rel)
            self.assertIn("8,660,000", text, "%s 里没有更正后的总资产" % rel)
            # 旧的合计不能再以"结论"的形态出现
            self.assertNotIn("NetWorth = 6,870,000", text, "%s 还按旧数下结论" % rel)
            self.assertNotIn("TotalAssets = 8,870,000", text, "%s 还按旧数下结论" % rel)
            # 而且旧数只允许出现在更正说明里
            head, sep, _tail = text.partition("**更正（")
            self.assertTrue(sep, "%s 里没有写更正说明" % rel)
            self.assertNotIn("6,870,000", head, "%s 前半段还留着旧数" % rel)
            self.assertNotIn("8,870,000", head, "%s 前半段还留着旧数" % rel)


# ---------------------------------------------------------------- 守卫


class TestTheEngineRefusesToGuess(unittest.TestCase):
    def test_a_missing_valuation_is_listed_not_zeroed(self):
        inp = ValuationInput(
            as_of_date=date(2026, 1, 5),
            base_currency="CNY",
            assets=(AssetPosition(asset_id="a1", name="房产", currency="CNY", amount=None),),
            cash=(CashBalance(currency="CNY", amount=D("1000")),),
        )
        sheet = compute_balance_sheet(inp)
        self.assertEqual(sheet.total_assets, D("1000"))
        self.assertEqual(len(sheet.unvalued), 1)
        self.assertEqual(sheet.unvalued[0].subject_id, "a1")
        self.assertEqual(sheet.unvalued[0].reason, "no_valuation")

    def test_a_missing_rate_is_listed_not_zeroed(self):
        inp = ValuationInput(
            as_of_date=date(2026, 1, 5),
            base_currency="CNY",
            assets=(
                AssetPosition(asset_id="a1", name="美股", currency="USD", amount=D("1000")),
            ),
            fx=_Fx({}),
        )
        sheet = compute_balance_sheet(inp)
        self.assertEqual(sheet.total_assets, D(0))
        self.assertEqual(len(sheet.unvalued), 1)
        self.assertEqual(sheet.unvalued[0].reason, "missing_fx")
        self.assertEqual(sheet.net_worth, D(0))

    def test_a_property_and_its_mortgage_cannot_be_counted_twice(self):
        inp = ValuationInput(
            as_of_date=date(2026, 1, 5),
            base_currency="CNY",
            assets=(
                AssetPosition(
                    asset_id="a1",
                    name="房产（已扣房贷）",
                    currency="CNY",
                    amount=D("6000000"),
                    amount_basis=AMOUNT_BASIS_NET,
                    linked_liability_id="liab1",
                ),
            ),
            liabilities=(
                LiabilityBalance(
                    liability_id="liab1", name="房贷", currency="CNY", amount=D("2000000")
                ),
            ),
        )
        with self.assertRaises(ValidationError) as ctx:
            compute_balance_sheet(inp)
        self.assertIn("扣了两次", str(ctx.exception))

    def test_a_gross_property_with_a_mortgage_is_fine(self):
        inp = ValuationInput(
            as_of_date=date(2026, 1, 5),
            base_currency="CNY",
            assets=(
                AssetPosition(
                    asset_id="a1",
                    name="房产",
                    currency="CNY",
                    amount=D("8000000"),
                    amount_basis=AMOUNT_BASIS_GROSS,
                    linked_liability_id="liab1",
                ),
            ),
            liabilities=(
                LiabilityBalance(
                    liability_id="liab1", name="房贷", currency="CNY", amount=D("2000000")
                ),
            ),
        )
        sheet = compute_balance_sheet(inp)
        self.assertEqual(sheet.net_worth, D("6000000"))
        self.assertEqual(sheet.linked_liabilities, {"a1": "liab1"})

    def test_negative_cash_is_refused(self):
        with self.assertRaises(ValidationError):
            CashBalance(currency="CNY", amount=D("-1"))

    def test_an_unknown_amount_basis_is_refused(self):
        with self.assertRaises(ValidationError):
            AssetPosition(
                asset_id="a1", name="房产", currency="CNY", amount=D("1"), amount_basis="净"
            )


# ---------------------------------------------------------------- 双时间轴


class TestTheTwoTimeAxes(unittest.TestCase):
    def _facts(self):
        return [
            HistoricalFact(
                subject_id="a1",
                valid_at=date(2026, 1, 5),
                recorded_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
                amount=D("1000"),
                method=VALUATION_METHOD_MANUAL,
                fact_id="v1",
            ),
            HistoricalFact(
                subject_id="a1",
                valid_at=date(2026, 1, 5),
                recorded_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
                amount=D("1200"),
                method=VALUATION_METHOD_MANUAL,
                fact_id="v2",
            ),
        ]

    def test_the_actual_view_is_what_we_knew_at_the_time(self):
        chosen = select_fact(
            self._facts(),
            date(2026, 1, 31),
            datetime(2026, 2, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(chosen.amount, D("1000"))
        self.assertEqual(chosen.fact_id, "v1")

    def test_the_restated_view_uses_what_we_know_today(self):
        chosen = select_fact(self._facts(), date(2026, 1, 31))
        self.assertEqual(chosen.amount, D("1200"))
        self.assertEqual(chosen.fact_id, "v2")

    def test_the_difference_between_the_two_views_is_measurable(self):
        comparison = compare_views(
            self._facts(),
            date(2026, 1, 31),
            datetime(2026, 2, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(comparison["n_restated"], 1)
        self.assertEqual(comparison["total_difference"], D("200"))

    def test_a_future_valuation_never_fills_in_the_past(self):
        facts = self._facts() + [
            HistoricalFact(
                subject_id="a1",
                valid_at=date(2026, 6, 1),
                recorded_at=datetime(2026, 6, 2, tzinfo=timezone.utc),
                amount=D("9999"),
                method=VALUATION_METHOD_MARKET,
                fact_id="v3",
            )
        ]
        chosen = select_fact(facts, date(2026, 1, 31))
        self.assertEqual(chosen.amount, D("1200"))

    def test_a_manual_valuation_is_not_overwritten_by_an_automatic_one(self):
        facts = [
            HistoricalFact(
                subject_id="a1",
                valid_at=date(2026, 1, 5),
                recorded_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
                amount=D("1000"),
                method=VALUATION_METHOD_MANUAL,
                fact_id="v1",
            ),
            HistoricalFact(
                subject_id="a1",
                valid_at=date(2026, 1, 5),
                recorded_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
                amount=D("1200"),
                method=VALUATION_METHOD_MARKET,
                fact_id="v2",
            ),
        ]
        chosen = select_fact(facts, date(2026, 1, 31))
        self.assertEqual(chosen.method, VALUATION_METHOD_MANUAL)
        self.assertEqual(chosen.amount, D("1000"))

    def test_no_candidate_is_none_not_zero(self):
        self.assertIsNone(select_fact([], date(2026, 1, 31)))


# ---------------------------------------------------------------- 归因


class TestTheAttribution(unittest.TestCase):
    def test_holding_a_position_is_all_market(self):
        result = attribute(
            from_marks=[PositionMark(asset_id="a1", quantity=D("100"), price_base=D("10"))],
            to_marks=[PositionMark(asset_id="a1", quantity=D("100"), price_base=D("12"))],
            net_worth_from=D("1000"),
            net_worth_to=D("1200"),
        )
        self.assertEqual(result.market_effect, D("200"))
        self.assertEqual(result.flow_effect, D(0))
        self.assertEqual(result.residual, D(0))

    def test_buying_is_not_the_market_giving_us_money(self):
        # 期末有 100 股 @12，期初一股没有（买价 10）→ 涨的 200 是价格差，
        # 不是"市场送的"，因为本金是我们自己掏的。
        result = attribute(
            from_marks=[],
            to_marks=[
                PositionMark(
                    asset_id="a1",
                    quantity=D("100"),
                    price_base=D("12"),
                    trade_price_base=D("10"),
                )
            ],
            net_worth_from=D("1000"),
            net_worth_to=D("1200"),
        )
        self.assertEqual(result.market_effect, D("200"))
        self.assertEqual(result.residual, D(0))

    def test_selling_at_a_higher_price_keeps_the_gain(self):
        result = attribute(
            from_marks=[
                PositionMark(
                    asset_id="a1", quantity=D("100"), price_base=D("10"), trade_price_base=D("12")
                )
            ],
            to_marks=[],
            net_worth_from=D("1000"),
            net_worth_to=D("1200"),
        )
        self.assertEqual(result.market_effect, D("200"))
        self.assertEqual(result.residual, D(0))

    def test_an_external_flow_is_not_the_market(self):
        result = attribute(
            from_marks=[],
            to_marks=[],
            net_worth_from=D("1000"),
            net_worth_to=D("3000"),
            flows=[ExternalFlow(flow_date=date(2026, 2, 1), amount=D("2000"), kind="salary")],
        )
        self.assertEqual(result.flow_effect, D("2000"))
        self.assertEqual(result.market_effect, D(0))
        self.assertEqual(result.residual, D(0))

    def test_a_fee_shows_up_in_the_residual(self):
        result = attribute(
            from_marks=[],
            to_marks=[],
            net_worth_from=D("1000"),
            net_worth_to=D("990"),
        )
        self.assertEqual(result.residual, D("-10"))

    def test_the_residual_is_never_forced_to_zero(self):
        result = attribute(
            from_marks=[],
            to_marks=[],
            net_worth_from=D("0"),
            net_worth_to=D("0"),
            flows=[ExternalFlow(flow_date=date(2026, 2, 1), amount=D("500"))],
        )
        self.assertEqual(result.residual, D("-500"))


# ---------------------------------------------------------------- 服务层


class WealthServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.ledger = LedgerService(self.db)
        self.service = WealthService(self.db)
        self.hh = self.ledger.create_household("我的家", base_currency="CNY")
        self.account = self.ledger.create_account(self.hh.id, "招行活期", "bank", "CNY")
        # 银行存款是**一条资产**（asset_type="cash"），不是流水里凭空多出来的一行。
        self.cash_asset = self.ledger.create_asset(
            self.hh.id,
            "招行活期存款",
            "cash",
            "CNY",
            account_id=self.account.id,
            asset_id="a-cash",
        )
        self.ledger.record_transaction(
            Transaction(
                id="t-dep",
                household_id=self.hh.id,
                asset_id=self.cash_asset.id,
                transaction_type=TX_DEPOSIT,
                transaction_date=date(2026, 1, 1),
                valid_at=date(2026, 1, 1),
                amount=D("1000000"),
                currency="CNY",
                account_id=self.account.id,
            )
        )
        # 银行存款的估值 —— 与流水一致。不一致的话 cash_check 会点名。
        self._valuation(
            "a-cash", "1000000", "CNY", date(2026, 1, 1), method=VALUATION_METHOD_MANUAL
        )

    def tearDown(self):
        self.db.close()

    def _fx(self, base, quote, rate, when=date(2026, 1, 5), source_id="src-test"):
        """存一条汇率。

        汇率行必须挂在**一个真实的数据源**上（表里有外键），
        所以先建数据源 —— 库里没有这条引用，数据库直接拒绝。
        """
        DataSourceRepository(self.db.connection).save(
            DataSource(id=source_id, name="测试数据源", provider_type="manual")
        )
        self.service.fx_rates.save(
            FxRate(
                base_currency=base,
                quote_currency=quote,
                rate_date=when,
                rate=D(rate),
                source_id=source_id,
            )
        )

    def _asset(self, asset_id, name, currency, asset_type="fund"):
        return self.ledger.create_asset(
            self.hh.id, name, asset_type, currency, account_id=self.account.id, asset_id=asset_id
        )

    def _valuation(self, asset_id, amount, currency, when, recorded_at=None, vid=None,
                   method=VALUATION_METHOD_MARKET):
        v = Valuation(
            id=vid or ("v-" + asset_id + "-" + when.isoformat()),
            asset_id=asset_id,
            valuation_date=when,
            amount=D(amount),
            currency=currency,
            method=method,
            recorded_at=recorded_at or datetime(when.year, when.month, when.day, tzinfo=timezone.utc),
        )
        self.ledger.record_valuation(v)
        return v

    def _second_household(self, with_valuation=True, deposit="500000"):
        """另起一个家，用来看"银行存款没有估值"时会发生什么。"""
        hh = self.ledger.create_household("第二个家", base_currency="CNY")
        account = self.ledger.create_account(hh.id, "第二个账户", "bank", "CNY")
        asset = self.ledger.create_asset(
            hh.id, "现金", "cash", "CNY", account_id=account.id, asset_id="a-cash2"
        )
        self.ledger.record_transaction(
            Transaction(
                id="t-dep2",
                household_id=hh.id,
                asset_id=asset.id,
                transaction_type=TX_DEPOSIT,
                transaction_date=date(2026, 1, 1),
                valid_at=date(2026, 1, 1),
                amount=D(deposit),
                currency="CNY",
                account_id=account.id,
            )
        )
        if with_valuation:
            self._valuation(
                "a-cash2", deposit, "CNY", date(2026, 1, 1), method=VALUATION_METHOD_MANUAL
            )
        return hh, account, asset


class TestTheServiceReadsTheLedger(WealthServiceTestCase):
    def test_the_net_worth_comes_from_cash_assets_and_liabilities(self):
        self._asset("a-us", "美股 ETF", "USD")
        self._valuation("a-us", "10000", "USD", date(2026, 1, 5))
        self._fx("USD", "CNY", "7.0")
        sheet = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(sheet.total_assets, D("1000000") + D("70000"))
        self.assertEqual(sheet.total_liabilities, D(0))
        self.assertEqual(sheet.net_worth, D("1070000"))

    def test_an_asset_without_a_valuation_is_listed(self):
        self._asset("a-none", "没估值的房", "CNY")
        sheet = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(len(sheet.unvalued), 1)
        self.assertEqual(sheet.unvalued[0].subject_id, "a-none")
        self.assertEqual(sheet.unvalued[0].reason, "no_valuation")

    def test_a_future_valuation_does_not_fill_in_the_past(self):
        self._asset("a-us", "美股 ETF", "USD")
        self._valuation("a-us", "10000", "USD", date(2026, 6, 1))
        sheet = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(sheet.total_assets, D("1000000"))
        self.assertEqual(len(sheet.unvalued), 1)

    def test_a_future_rate_does_not_fill_in_the_past(self):
        # 汇率也不能用未来那天的 —— 那和"用今天的价格回填历史"是同一件事
        self._asset("a-us", "美股 ETF", "USD")
        self._valuation("a-us", "10000", "USD", date(2026, 1, 5))
        self._fx("USD", "CNY", "7.0", when=date(2026, 6, 1))
        sheet = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(sheet.total_assets, D("1000000"))
        self.assertEqual([u.subject_id for u in sheet.unvalued], ["a-us"])
        self.assertEqual(sheet.unvalued[0].reason, "missing_fx")

    def test_a_liability_without_a_balance_is_listed(self):
        self.ledger.record_liability(
            Liability(
                id="liab-1",
                household_id=self.hh.id,
                name="房贷",
                liability_type="mortgage",
                currency="CNY",
                original_principal=D("2000000"),
                outstanding_principal=D("0"),
            )
        )
        sheet = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(sheet.total_liabilities, D(0))
        self.assertEqual(len(sheet.unvalued), 1)
        self.assertEqual(sheet.unvalued[0].subject_type, "liability")

    def test_a_liability_snapshot_gives_the_balance(self):
        self.ledger.record_liability(
            Liability(
                id="liab-1",
                household_id=self.hh.id,
                name="房贷",
                liability_type="mortgage",
                currency="CNY",
                original_principal=D("2000000"),
                outstanding_principal=D("2000000"),
            )
        )
        self.ledger.record_liability_snapshot(
            LiabilitySnapshot(
                id="ls-1",
                liability_id="liab-1",
                as_of_date=date(2026, 1, 5),
                outstanding_principal=D("1900000"),
                currency="CNY",
            )
        )
        sheet = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(sheet.total_liabilities, D("1900000"))
        self.assertEqual(sheet.net_worth, D("1000000") - D("1900000"))


class TestTheCashIsCountedOnce(WealthServiceTestCase):
    """银行存款只算一次 —— 资产表里那一条，不是流水余额再加一遍。

    账本里"现金"有两个来源：一条 ``asset_type="cash"`` 的资产，
    以及流水算出来的余额。**两份是同一笔钱的两个证据**，不是两笔钱。
    """

    def test_the_cash_asset_is_the_only_cash_line(self):
        sheet = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        cash_lines = [line for line in sheet.asset_lines if line.asset_id == "a-cash"]
        self.assertEqual(len(cash_lines), 1)
        self.assertEqual(cash_lines[0].base_amount, D("1000000"))
        # 流水算出来的现金**没有**被另起一行加进来
        self.assertEqual([x for x in sheet.asset_lines if x.asset_id.startswith("cash:")], [])
        self.assertEqual(sheet.total_assets, D("1000000"))

    def test_the_ledger_cash_comes_from_the_transactions(self):
        self.assertEqual(
            self.service.ledger_cash(self.hh.id, date(2026, 1, 31)),
            {"CNY": D("1000000")},
        )

    def test_the_two_cash_numbers_are_compared_not_guessed(self):
        check = self.service.cash_check(self.hh.id, date(2026, 1, 31))
        self.assertTrue(check["ok"])
        self.assertEqual(check["differences"], {})
        self.assertEqual(check["from_transactions"], {"CNY": "1000000"})
        self.assertEqual(check["valued_assets"], {"CNY": "1000000"})

    def test_a_cash_asset_without_a_valuation_is_named(self):
        hh, _account, _asset = self._second_household(with_valuation=False)
        sheet = self.service.balance_sheet(hh.id, date(2026, 1, 31))
        # 缺估值 → 进"未完成估值"清单，不填零
        self.assertEqual([u.subject_id for u in sheet.unvalued], ["a-cash2"])
        self.assertEqual(sheet.total_assets, D(0))
        # 而且两份证据对不上这件事要说出来
        check = self.service.cash_check(hh.id, date(2026, 1, 31))
        self.assertFalse(check["ok"])
        self.assertEqual(check["differences"], {"CNY": "-500000"})

    def test_a_missed_transaction_is_named_too(self):
        # 流水说 100 万，估值说 80 万 → 差额要看得见，不能悄悄取一个
        self._valuation(
            "a-cash", "800000", "CNY", date(2026, 1, 10),
            vid="v-a-cash-2026-01-10", method=VALUATION_METHOD_MANUAL,
        )
        check = self.service.cash_check(self.hh.id, date(2026, 1, 31))
        self.assertFalse(check["ok"])
        self.assertEqual(check["differences"], {"CNY": "-200000"})

    def test_the_payload_carries_the_reconciliation(self):
        payload = self.service.payload(self.hh.id, date(2026, 1, 31))
        self.assertIn("cash_reconciliation", payload)
        self.assertTrue(payload["cash_reconciliation"]["ok"])


class TestTheBacktestAndTheLedgerAgree(WealthServiceTestCase):
    """INV-04：回测侧和账本侧记**同一笔买卖**，算出来的数字必须一样。

    两个引擎本来互不相干：一个跑行情，一个读流水。
    这里让它们做同一件事 —— 拿 100 万买一只 20 块的 ETF ——
    然后对**现金**和**份额**。对不上就是有一边错了。
    """

    def _run_the_backtest(self):
        dates = ["2026-01-05", "2026-01-06"]
        mat = {"ETF": [20.0, 20.0]}
        return backtest(
            const_weights({"ETF": 1.0}),
            mat,
            dates,
            start_cash=1_000_000.0,
            fee_bps=0.0,
            slip_bps=0.0,
            rebal_dates=["2026-01-05"],
        )

    def test_the_same_buy_gives_the_same_cash_and_the_same_shares(self):
        result = self._run_the_backtest()
        buys = [t for t in result["trades"] if t["side"] == "buy"]
        self.assertEqual(len(buys), 1)
        trade = buys[0]
        shares = D(str(trade["value"] / trade["px"]))

        # 账本里记**同一笔**买卖
        self._asset("a-etf", "ETF", "CNY")
        self.ledger.record_transaction(
            Transaction(
                id="t-buy",
                household_id=self.hh.id,
                asset_id="a-etf",
                transaction_type=TX_BUY,
                transaction_date=date(2026, 1, 5),
                valid_at=date(2026, 1, 5),
                amount=D(str(trade["value"])),
                currency="CNY",
                account_id=self.account.id,
                quantity=shares,
                unit_price=D(str(trade["px"])),
            )
        )

        final = result["final_state"]
        # 引擎这边：买入花了多少、还剩多少
        self.assertAlmostEqual(final.cash, 1_000_000.0 - trade["value"], places=9)
        # 账本这边：流水算出来的现金
        ledger_cash = self.service.ledger_cash(self.hh.id, date(2026, 1, 31))
        self.assertEqual(ledger_cash["CNY"], D(str(final.cash)))
        # 账本这边：流水重算出来的持仓
        states = self.ledger.rebuild_holdings(self.hh.id, as_of_date=date(2026, 1, 31))
        self.assertEqual(states[("a-etf", self.account.id)].quantity, shares)
        # 引擎这边：份额
        self.assertAlmostEqual(final.positions["ETF"], float(shares), places=9)

    def test_the_two_engines_disagree_when_the_ledger_forgets_the_cash(self):
        result = self._run_the_backtest()
        trade = [t for t in result["trades"] if t["side"] == "buy"][0]
        shares = D(str(trade["value"] / trade["px"]))
        # 账本这边只存了 90 万（引擎那边是 100 万）—— 差在入账上
        hh, account, _asset = self._second_household(with_valuation=False, deposit="900000")
        self.ledger.create_asset(
            hh.id, "ETF", "fund", "CNY", account_id=account.id, asset_id="a-etf2"
        )
        self.ledger.record_transaction(
            Transaction(
                id="t-buy2",
                household_id=hh.id,
                asset_id="a-etf2",
                transaction_type=TX_BUY,
                transaction_date=date(2026, 1, 5),
                valid_at=date(2026, 1, 5),
                amount=D(str(trade["value"])),
                currency="CNY",
                account_id=account.id,
                quantity=shares,
                unit_price=D(str(trade["px"])),
            )
        )
        ledger_cash = self.service.ledger_cash(hh.id, date(2026, 1, 31))
        final = result["final_state"]
        # 份额还是一样（同一笔买卖），现金差 10 万 —— 对不上就是有一边错了
        self.assertNotEqual(ledger_cash["CNY"], D(str(final.cash)))
        self.assertEqual(ledger_cash["CNY"], D("900000") - D(str(trade["value"])))


class TestTheHouseholdTotalSurvivesAMove(WealthServiceTestCase):
    """Phase 5 Gate：资产在账户之间搬家，家庭总资产不变。

    搬家不是收入，也不是支出 —— 钱没多也没少，只是换了个抽屉。
    """

    def test_moving_an_asset_to_another_account_does_not_change_the_total(self):
        self._asset("a-us", "美股 ETF", "USD")
        self._valuation("a-us", "10000", "USD", date(2026, 1, 5))
        self._fx("USD", "CNY", "7.0")
        before = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(before.total_assets, D("1070000"))

        other = self.ledger.create_account(self.hh.id, "另一个账户", "bank", "CNY")
        moved = replace(self.service.assets.get("a-us"), account_id=other.id)
        self.service.assets.save(moved)

        after = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(after.total_assets, before.total_assets)
        self.assertEqual(after.net_worth, before.net_worth)
        # 资产还在，只是换了账户
        self.assertEqual([line.asset_id for line in after.asset_lines], ["a-cash", "a-us"])

    def test_moving_cash_between_accounts_does_not_change_the_household_total(self):
        before = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        other = self.ledger.create_account(self.hh.id, "另一个账户", "bank", "CNY")
        self.ledger.record_transaction(
            Transaction(
                id="t-move",
                household_id=self.hh.id,
                asset_id=self.cash_asset.id,
                transaction_type=TX_TRANSFER,
                transaction_date=date(2026, 1, 2),
                valid_at=date(2026, 1, 2),
                amount=D("300000"),
                currency="CNY",
                account_id=self.account.id,
            )
        )
        after = self.service.balance_sheet(self.hh.id, date(2026, 1, 31))
        self.assertEqual(after.total_assets, before.total_assets)
        self.assertEqual(after.net_worth, before.net_worth)
        # 流水口径也不该变：账户间搬运在家庭层面净额为零
        self.assertEqual(self.service.ledger_cash(self.hh.id, date(2026, 1, 31))["CNY"],
                         D("1000000"))
        check = self.service.cash_check(self.hh.id, date(2026, 1, 31), sheet=after)
        self.assertTrue(check["ok"])


class TestTheSameInputGivesTheSameAnswer(WealthServiceTestCase):
    def test_computing_twice_gives_byte_identical_numbers(self):
        self._asset("a-us", "美股 ETF", "USD")
        self._valuation("a-us", "10000", "USD", date(2026, 1, 5))
        self._fx("USD", "CNY", "7.0")
        first = self.service.payload(self.hh.id, date(2026, 1, 31))
        second = self.service.payload(self.hh.id, date(2026, 1, 31))
        self.assertEqual(
            json.dumps(first, sort_keys=True, ensure_ascii=False),
            json.dumps(second, sort_keys=True, ensure_ascii=False),
        )

    def test_the_data_revision_is_the_same_for_the_same_input(self):
        inp = self.service.valuation_input(self.hh.id, date(2026, 1, 31))
        again = self.service.valuation_input(self.hh.id, date(2026, 1, 31))
        self.assertEqual(
            self.service.data_revision(inp, self.hh.id),
            self.service.data_revision(again, self.hh.id),
        )

    def test_a_different_rate_is_a_different_revision(self):
        self._asset("a-us", "美股 ETF", "USD")
        self._valuation("a-us", "10000", "USD", date(2026, 1, 5))
        inp = self.service.valuation_input(self.hh.id, date(2026, 1, 31))
        before = self.service.data_revision(inp, self.hh.id)
        self._fx("USD", "CNY", "7.1")
        after_inp = self.service.valuation_input(self.hh.id, date(2026, 1, 31))
        self.assertNotEqual(before, self.service.data_revision(after_inp, self.hh.id))

    def test_saving_the_same_snapshot_twice_does_not_duplicate_it(self):
        self.service.snapshot(self.hh.id, date(2026, 1, 31))
        self.service.snapshot(self.hh.id, date(2026, 1, 31))
        rows = self.service.snapshots.list_by_household(self.hh.id)
        self.assertEqual(len(rows), 1)

    def test_the_snapshot_carries_the_revision_and_the_calculation_version(self):
        snap = self.service.snapshot(self.hh.id, date(2026, 1, 31))
        self.assertTrue(snap.data_revision.startswith("rev:"))
        self.assertTrue(snap.calculation_version)
        stored = self.service.snapshots.get(snap.id)
        self.assertIsNotNone(stored)
        self.assertEqual(stored.net_worth, snap.net_worth)


class TestTheServiceShowsTheRestatements(WealthServiceTestCase):
    def test_a_later_revision_shows_up_as_a_restatement(self):
        self._asset("a-us", "美股 ETF", "USD")
        self._valuation(
            "a-us",
            "10000",
            "USD",
            date(2026, 1, 5),
            recorded_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
            vid="v1",
        )
        self._valuation(
            "a-us",
            "12000",
            "USD",
            date(2026, 1, 5),
            recorded_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
            vid="v2",
        )
        report = self.service.restatements(
            self.hh.id, date(2026, 1, 31), datetime(2026, 2, 1, tzinfo=timezone.utc)
        )
        self.assertEqual(report["n_restated"], 1)
        self.assertEqual(report["total_difference"], "2000")
        self.assertEqual(report["items"][0]["actual_amount"], "10000")
        self.assertEqual(report["items"][0]["restated_amount"], "12000")

    def test_the_actual_view_uses_the_old_number(self):
        self._asset("a-us", "美股 ETF", "USD")
        self._fx("USD", "CNY", "7.0")
        self._valuation(
            "a-us",
            "10000",
            "USD",
            date(2026, 1, 5),
            recorded_at=datetime(2026, 1, 6, tzinfo=timezone.utc),
            vid="v1",
        )
        self._valuation(
            "a-us",
            "12000",
            "USD",
            date(2026, 1, 5),
            recorded_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
            vid="v2",
        )
        sheet = self.service.balance_sheet(
            self.hh.id, date(2026, 1, 31), datetime(2026, 2, 1, tzinfo=timezone.utc)
        )
        asset_line = [line for line in sheet.asset_lines if line.asset_id == "a-us"][0]
        self.assertEqual(asset_line.amount, D("10000"))
        self.assertEqual(asset_line.valuation_id, "v1")


if __name__ == "__main__":
    unittest.main()
