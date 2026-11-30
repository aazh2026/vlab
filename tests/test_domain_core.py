# -*- coding: utf-8 -*-
"""领域基础：金额、币种、日期、来源标记。

这几个值对象是整个财富账本的地基，所以单独一组测试钉住它们的行为，
尤其是**几条"拒绝"的行为**：

* 金额拒绝 float（``Decimal(0.1)`` 会变成 0.1000000000000000055…）。
* 两种币种的金额不能直接相加（那等于隐式换算）。
* 汇率取不到时返回 ``None``，**不返回 0 也不返回 1**。
* 坏数据（负价格）要报错，**不能当成"没有数据"**。

**如何运行**::

    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from datetime import date, datetime
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab.core.currency import (  # noqa: E402
    FxRate,
    InMemoryFxTable,
    normalize_currency,
)
from vlab.core.dates import (  # noqa: E402
    add_months,
    add_years,
    days_between,
    format_date,
    parse_date,
    parse_timestamp,
    year_fraction,
)
from vlab.core.errors import (  # noqa: E402
    CurrencyMismatchError,
    ValidationError,
)
from vlab.core.money import Money  # noqa: E402
from vlab.core.provenance import (  # noqa: E402
    PROVENANCE_ACTUAL,
    PROVENANCE_ALL,
    PROVENANCE_PROXY,
    PROVENANCE_SYNTHETIC,
    PROVENANCE_USER_ENTERED,
    QUALITY_ALL,
    QUALITY_OK,
)


class TestMoneyRefusesToGuess(unittest.TestCase):
    """金额不许"差不多就行"。"""

    def test_float_is_rejected_outright(self):
        with self.assertRaises(ValidationError):
            Money(0.1, "CNY")

    def test_int_and_str_are_fine(self):
        self.assertEqual(Money(100, "CNY").amount, Decimal(100))
        self.assertEqual(Money("100.25", "CNY").amount, Decimal("100.25"))

    def test_currency_is_normalized_to_upper_case(self):
        self.assertEqual(Money("1", "cny").currency, "CNY")

    def test_currency_must_be_three_letters(self):
        for bad in ("CN", "CNYX", "123", ""):
            with self.assertRaises(ValidationError):
                Money("1", bad)

    def test_bool_is_not_an_amount(self):
        with self.assertRaises(ValidationError):
            Money(True, "CNY")


class TestMoneyRefusesImplicitConversion(unittest.TestCase):
    """跨币种运算必须显式换算。"""

    def test_adding_two_currencies_raises(self):
        with self.assertRaises(CurrencyMismatchError):
            Money("100", "CNY") + Money("1", "USD")

    def test_multiplying_two_money_values_raises(self):
        with self.assertRaises(CurrencyMismatchError):
            Money("100", "CNY") * Money("2", "CNY")

    def test_multiplying_by_a_scalar_is_allowed(self):
        self.assertEqual((Money("100", "CNY") * 2).amount, Decimal(200))

    def test_subtracting_two_currencies_raises(self):
        with self.assertRaises(CurrencyMismatchError):
            Money("100", "CNY") - Money("1", "USD")

    def test_comparing_two_currencies_is_false_not_an_error(self):
        """比较不该抛异常 —— 不同币种就是"不相等"。"""
        self.assertNotEqual(Money("100", "CNY"), Money("100", "USD"))

    def test_equality_uses_amount_and_currency(self):
        self.assertEqual(Money("100.00", "CNY"), Money("100", "CNY"))
        self.assertEqual(hash(Money("100.00", "CNY")), hash(Money("100", "CNY")))


class TestMoneyRoundsOnlyAtTheEdge(unittest.TestCase):
    """中间不舍入，输出才舍入。"""

    def test_quantize_uses_the_currencies_minor_units(self):
        self.assertEqual(Money("1.005", "CNY").quantize().amount, Decimal("1.00"))
        self.assertEqual(Money("1.5", "JPY").quantize().amount, Decimal("2"))

    def test_kwd_has_three_minor_units(self):
        self.assertEqual(Money("1.2345", "KWD").quantize().amount, Decimal("1.234"))

    def test_arithmetic_keeps_full_precision(self):
        total = Money("0.1", "CNY") + Money("0.2", "CNY")
        self.assertEqual(total.amount, Decimal("0.3"))

    def test_is_zero_and_is_negative(self):
        self.assertTrue(Money("0", "CNY").is_zero())
        self.assertTrue(Money("-1", "CNY").is_negative())


class TestFxRatesArePointInTime(unittest.TestCase):
    """汇率是"某一天的值"，不是"当前值"。"""

    def test_currency_code_is_normalized(self):
        self.assertEqual(normalize_currency(" usd "), "USD")

    def test_a_rate_must_be_positive(self):
        with self.assertRaises(ValidationError):
            FxRate("USD", "CNY", date(2025, 1, 1), Decimal(0))
        with self.assertRaises(ValidationError):
            FxRate("USD", "CNY", date(2025, 1, 1), Decimal("-7"))

    def test_a_rate_cannot_have_the_same_currency_on_both_sides(self):
        with self.assertRaises(ValidationError):
            FxRate("USD", "USD", date(2025, 1, 1), Decimal(1))

    def test_inverse_flips_the_pair(self):
        r = FxRate("USD", "CNY", date(2025, 1, 1), Decimal("7.2"))
        inv = r.inverse()
        self.assertEqual(inv.base_currency, "CNY")
        self.assertEqual(inv.quote_currency, "USD")
        self.assertEqual(inv.rate, Decimal(1) / Decimal("7.2"))

    def test_missing_rate_returns_none_not_zero_and_not_one(self):
        table = InMemoryFxTable([])
        self.assertIsNone(table.rate("USD", "CNY", date(2025, 1, 1)))

    def test_same_currency_converts_to_exactly_one(self):
        table = InMemoryFxTable([])
        self.assertEqual(table.rate("CNY", "CNY", date(2025, 1, 1)), Decimal(1))

    def test_the_rate_in_effect_is_the_latest_one_on_or_before_the_date(self):
        table = InMemoryFxTable([
            FxRate("USD", "CNY", date(2025, 1, 1), Decimal("7.0")),
            FxRate("USD", "CNY", date(2025, 6, 1), Decimal("7.2")),
            FxRate("USD", "CNY", date(2025, 12, 1), Decimal("7.4")),
        ])
        self.assertEqual(table.rate("USD", "CNY", date(2025, 3, 1)), Decimal("7.0"))
        self.assertEqual(table.rate("USD", "CNY", date(2025, 6, 1)), Decimal("7.2"))
        self.assertEqual(table.rate("USD", "CNY", date(2025, 11, 30)), Decimal("7.2"))
        # 早于第一条的日期 —— 取不到，不是取到最早的
        self.assertIsNone(table.rate("USD", "CNY", date(2024, 12, 31)))

    def test_triangle_conversion_goes_through_the_intermediate_currency(self):
        table = InMemoryFxTable(
            [
                FxRate("HKD", "USD", date(2025, 1, 1), Decimal("0.125")),
                FxRate("USD", "CNY", date(2025, 1, 1), Decimal("7.2")),
            ],
            intermediate=("USD",),
        )
        rate, chain = table.rate_with_detail("HKD", "CNY", date(2025, 1, 1))
        self.assertEqual(rate, Decimal("0.125") * Decimal("7.2"))
        self.assertEqual(len(chain), 2)


class TestDatesAreParsedNotGuessed(unittest.TestCase):
    """日期解析有明确边界。"""

    def test_parse_iso_date(self):
        self.assertEqual(parse_date("2025-01-10"), date(2025, 1, 10))

    def test_parse_a_datetime_takes_the_date_part(self):
        self.assertEqual(parse_date("2025-01-10T09:30:00"), date(2025, 1, 10))

    def test_parse_rejects_garbage(self):
        with self.assertRaises(ValidationError):
            parse_date("not-a-date")

    def test_format_date_round_trips(self):
        self.assertEqual(format_date(date(2025, 1, 10)), "2025-01-10")
        self.assertEqual(format_date(None), "")

    def test_parse_timestamp_handles_none(self):
        self.assertIsNone(parse_timestamp(None))
        self.assertEqual(
            parse_timestamp("2025-01-10T09:30:00"), datetime(2025, 1, 10, 9, 30)
        )

    def test_days_between_counts_calendar_days(self):
        self.assertEqual(days_between(date(2025, 1, 1), date(2025, 1, 31)), 30)

    def test_add_years_and_months(self):
        self.assertEqual(add_years(date(2024, 2, 29), 1), date(2025, 2, 28))
        self.assertEqual(add_months(date(2025, 1, 31), 1), date(2025, 2, 28))

    def test_year_fraction_uses_365_days(self):
        self.assertAlmostEqual(
            year_fraction(date(2025, 1, 1), date(2026, 1, 1)), 1.0, places=6
        )


class TestProvenanceIsExplicit(unittest.TestCase):
    """每个数字都要说清是谁给的。"""

    def test_all_five_provenance_kinds_exist(self):
        self.assertEqual(
            set(PROVENANCE_ALL),
            {"actual", "proxy", "synthetic", "user_entered", "imported"},
        )

    def test_proxy_and_synthetic_are_not_the_same_thing(self):
        self.assertNotEqual(PROVENANCE_PROXY, PROVENANCE_SYNTHETIC)

    def test_user_entered_is_its_own_kind(self):
        self.assertEqual(PROVENANCE_USER_ENTERED, "user_entered")

    def test_quality_statuses_include_quarantine(self):
        self.assertIn("QUARANTINED", QUALITY_ALL)
        self.assertEqual(QUALITY_OK, "OK")


if __name__ == "__main__":
    unittest.main()
