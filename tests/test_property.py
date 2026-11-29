# -*- coding: utf-8 -*-
"""房产模块回归测试 / Property module regression tests.

这些用例钉死"持币 vs 持房"计算里的每一个易错点，
和策略回测的测试一样，是这个仓库最有价值的资产。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab import property as P   # noqa: E402


class TestMonthGrid(unittest.TestCase):
    """月份轴必须连续、且含首尾月。"""

    def test_basic(self):
        m = P.month_grid("2026-01-01", "2026-04-01")
        self.assertEqual(m, ["2026-01", "2026-02", "2026-03", "2026-04"])
        self.assertEqual(len(m), 4)

    def test_crosses_year(self):
        m = P.month_grid("2025-11-01", "2026-02-01")
        self.assertEqual(m, ["2025-11", "2025-12", "2026-01", "2026-02"])

    def test_single_month(self):
        self.assertEqual(P.month_grid("2026-03-01", "2026-03-01"),
                         ["2026-03"])

    def test_months_between(self):
        self.assertEqual(P.months_between("2026-01-01", "2026-12-01"), 12)
        self.assertEqual(P.months_between("2026-01-01", "2026-01-01"), 1)


class TestMortgage(unittest.TestCase):
    """等额本息：月供、期末余额、利息总额。"""

    def test_payment_matches_formula(self):
        p, rate, years = 1_000_000.0, 0.03, 30
        m = P.mortgage_payment(p, rate, years)
        r = rate / 12.0
        n = years * 12
        expect = p * r * (1 + r) ** n / ((1 + r) ** n - 1)
        self.assertAlmostEqual(m, expect, places=6)

    def test_zero_rate_is_principal_only(self):
        m = P.mortgage_payment(120_000.0, 0.0, 10)
        self.assertAlmostEqual(m, 1000.0, places=6)

    def test_amortization_ends_at_zero(self):
        rows = P.amortization(1_000_000.0, 0.03, 30)
        self.assertEqual(len(rows), 360)
        self.assertAlmostEqual(rows[-1]["balance"], 0.0, places=6)

    def test_principal_sums_to_loan(self):
        loan = 1_000_000.0
        rows = P.amortization(loan, 0.035, 20)
        self.assertAlmostEqual(sum(r["principal"] for r in rows), loan, places=4)

    def test_interest_decreases_over_time(self):
        rows = P.amortization(1_000_000.0, 0.04, 30)
        self.assertGreater(rows[0]["interest"], rows[-1]["interest"])

    def test_payment_stable_except_last(self):
        rows = P.amortization(1_000_000.0, 0.03, 30)
        self.assertAlmostEqual(rows[0]["payment"], rows[100]["payment"], places=6)

    def test_last_payment_clears_balance(self):
        """末期月供可以与之前不同，但必须把余额还清。"""
        rows = P.amortization(500_000.0, 0.028, 15)
        self.assertAlmostEqual(rows[-1]["balance"], 0.0, places=6)
        self.assertGreaterEqual(rows[-1]["payment"], rows[0]["payment"] - 1)


class TestPricePath(unittest.TestCase):
    """房价路径必须按月复利，且起点等于 p0。"""

    def test_starts_at_p0(self):
        vals = P.property_value_path(1_000_000.0, 0.02,
                                     P.month_grid("2026-01-01", "2026-12-01"),
                                     "2026-01-01")
        self.assertAlmostEqual(vals[0], 1_000_000.0, places=6)

    def test_annual_growth_over_12_months(self):
        months = P.month_grid("2026-01-01", "2027-01-01")
        vals = P.property_value_path(1_000_000.0, 0.03, months, "2026-01-01")
        # 13 个月度点，最后一个正好是 12 个月之后
        self.assertAlmostEqual(vals[-1] / vals[0], 1.03, places=4)

    def test_monotonic_increasing(self):
        months = P.month_grid("2026-01-01", "2028-01-01")
        vals = P.property_value_path(1_000_000.0, 0.02, months, "2026-01-01")
        self.assertEqual(vals, sorted(vals))


class TestCompare(unittest.TestCase):
    """持币 vs 持房的核心守恒关系。"""

    def setUp(self):
        self.a = dict(P.ASSUMPTIONS)
        self.p0 = self.a["price_per_sqm"] * self.a["area_sqm"]
        self.months = P.month_grid("2026-01-01", "2029-01-01")

    def test_cash_initial_equals_down_plus_buy_cost(self):
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        self.assertAlmostEqual(r["cash_series"][0],
                               r["down_payment"] + r["buy_cost"], places=6)

    def test_loan_plus_down_equals_price(self):
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        self.assertAlmostEqual(r["loan"] + r["down_payment"], self.p0, places=4)

    def test_cash_grows_at_cash_apy(self):
        """无房无贷时，现金侧应严格按 cash_apy 月复利增长。"""
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        rate = self.a["cash_apy"] / 12.0
        self.assertAlmostEqual(r["cash_series"][1], r["cash_series"][0] * (1 + rate),
                               places=4)

    def test_house_equity_definition(self):
        """持房总财富 = 市值 - 剩余贷款 + 累计净现金流。"""
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        self.assertAlmostEqual(r["house_equity"][0],
                               r["price_path"][0] - r["loan"], places=6)

    def test_diff_is_house_minus_cash(self):
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        for i in range(len(self.months)):
            self.assertAlmostEqual(r["diff"][i],
                                   r["house_equity"][i] - r["cash_series"][i],
                                   places=6)

    def test_no_recursion(self):
        """求解器嵌套调用不得无限递归（回归保护）。"""
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        self.assertIsNotNone(r["final_diff"])

    def test_breakeven_rent_makes_diff_zero(self):
        """用保本租金回代，终值差额应接近 0。"""
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        be = r["breakeven_rent"]
        self.assertIsNotNone(be)
        r2 = P.compare(self.months, "2026-01-01", self.p0, be, self.a,
                       price_growth=r["price_growth"])
        self.assertAlmostEqual(r2["final_diff"], 0.0, delta=max(abs(r["final_diff"]) * 0.05, 1.0))

    def test_breakeven_growth_makes_diff_zero(self):
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        g = r["breakeven_price_growth"]
        self.assertIsNotNone(g)
        r2 = P.compare(self.months, "2026-01-01", self.p0,
                       self.a["monthly_rent"], self.a, price_growth=g)
        self.assertAlmostEqual(r2["final_diff"], 0.0, delta=max(abs(r["final_diff"]) * 0.05, 1.0))

    def test_carry_is_net_yield_minus_rate(self):
        r = P.compare(self.months, "2026-01-01", self.p0,
                      self.a["monthly_rent"], self.a)
        self.assertAlmostEqual(r["carry"],
                               r["net_rent_yield"] - self.a["mortgage_rate"],
                               places=9)

    def test_higher_rent_improves_house_side(self):
        lo = P.compare(self.months, "2026-01-01", self.p0, 5000.0, self.a)
        hi = P.compare(self.months, "2026-01-01", self.p0, 7000.0, self.a)
        self.assertGreater(hi["final_house"], lo["final_house"])

    def test_lower_price_improves_cash_side_ratio(self):
        """同样的租金，买入价越低，租售比越高，carry 越不负。"""
        hi = P.compare(self.months, "2026-01-01", self.p0 * 1.2,
                       self.a["monthly_rent"], self.a)
        lo = P.compare(self.months, "2026-01-01", self.p0 * 0.8,
                       self.a["monthly_rent"], self.a)
        self.assertGreater(lo["net_rent_yield"], hi["net_rent_yield"])

    def test_requires_two_months(self):
        with self.assertRaises(ValueError):
            P.compare(["2026-01"], "2026-01-01", self.p0, 6000.0, self.a)


class TestSensitivity(unittest.TestCase):
    """敏感性网格：结论必须在参数区间内一致才稳健。"""

    def setUp(self):
        self.a = dict(P.ASSUMPTIONS)
        self.months = P.month_grid("2026-01-01", "2029-01-01")

    def test_grid_shape(self):
        s = P.sensitivity(self.months, "2026-01-01", self.a)
        self.assertEqual(len(s["grid"]), len(s["prices"]) * len(s["rents"]))
        for row in s["grid"]:
            self.assertEqual(len(row["cells"]), len(s["rates"]))

    def test_sign_flag_is_consistent(self):
        s = P.sensitivity(self.months, "2026-01-01", self.a)
        if s["all_same_sign"]:
            self.assertTrue(s["sign_positive_count"] in (0, s["total"]))
        else:
            self.assertTrue(0 < s["sign_positive_count"] < s["total"])

    def test_monotonic_in_rent(self):
        """同一价格下，租金越高差额越大（网格内可验证）。"""
        s = P.sensitivity(self.months, "2026-01-01", self.a,
                          rents=[0.8, 1.2], prices=[1.0], rates=[0.03])
        lo = s["grid"][0]["cells"][0]["final_diff"]
        hi = s["grid"][1]["cells"][0]["final_diff"]
        self.assertGreater(hi, lo)


class TestMonthlyReturns(unittest.TestCase):
    """日频净值 -> 月频收益率。"""

    def test_monthly_returns_from_flat_equity(self):
        eq = [100.0] * 300
        dates = ["2026-%02d-%02d" % (1 + i // 28, 1 + i % 28)
                 for i in range(300)]
        mr = P.monthly_returns_from_equity(eq, dates)
        for r in mr:
            self.assertAlmostEqual(r, 0.0, places=9)

    def test_monthly_returns_compound(self):
        """首月为基期返回 0；此后每月是相对上月的收益率。"""
        eq = [100.0, 110.0, 121.0]
        dates = ["2026-01-01", "2026-02-01", "2026-03-01"]
        mr = P.monthly_returns_from_equity(eq, dates)
        self.assertEqual(len(mr), 3)
        self.assertAlmostEqual(mr[0], 0.0, places=9)   # 基期
        self.assertAlmostEqual(mr[1], 0.10, places=9)   # 100 -> 110
        self.assertAlmostEqual(mr[2], 0.10, places=9)   # 110 -> 121

    def test_average_monthly_return(self):
        """均值只统计基期之后的月份（这里是 1 月->2 月、2 月->3 月两段）。"""
        eq = [100.0, 101.0, 102.0]
        dates = ["2026-01-01", "2026-02-01", "2026-03-01"]
        expect = ((101.0 / 100.0 - 1.0) + (102.0 / 101.0 - 1.0)) / 2.0
        self.assertAlmostEqual(P.average_monthly_return(eq, dates),
                               expect, places=9)


class TestBuildSection(unittest.TestCase):
    """面板区块构建。"""

    def test_builds_with_downsampling(self):
        r = P.build_property_section("2026-01-01", 5)
        self.assertEqual(len(r["months_downsampled"]),
                         len(r["cash_downsampled"]))
        self.assertEqual(len(r["months_downsampled"]),
                         len(r["house_downsampled"]))
        self.assertEqual(len(r["months_downsampled"]),
                         len(r["diff_downsampled"]))

    def test_carries_disclaimer(self):
        r = P.build_property_section("2026-01-01", 3)
        self.assertIn("不构成", r["note_zh"])
        self.assertIn("not decision-grade", r["note_en"])

    def test_includes_sensitivity(self):
        r = P.build_property_section("2026-01-01", 3)
        self.assertIn("sensitivity", r)
        self.assertIn("all_same_sign", r["sensitivity"])


class TestEveryAssumptionIsOnDisplay(unittest.TestCase):
    """结论是被哪些假设撑起来的，读者必须看得见 —— 少列一个就等于藏一个。

    以前面板只给结论、不给假设：读者看到"持房占优"，却不知道那是一组
    **未核验的占位数字**（租金多少、房贷利率多少、空置损耗多少）撑出来的。
    现在假设全部列出来，而且**没参与计算的假设会被标出来** ——
    ``sell_cost_rate``（卖出端税费 5%）在这套模型里根本没生效（按市值
    计价、到期不卖出），混在"已计入"里就是在骗人。
    """

    def test_every_assumption_gets_a_row(self):
        rows = P.assumption_rows()
        shown = {r["key"] for r in rows}
        twins = {r["value_en_key"] for r in rows if r.get("value_en_key")}
        missing = sorted(set(P.ASSUMPTIONS) - shown - twins)
        self.assertEqual(missing, [],
                         msg="这些假设没有出现在面板的假设清单里：%s" % missing)

    def test_every_row_has_an_english_twin(self):
        for r in P.assumption_rows():
            self.assertTrue(r["label_zh"], r["key"])
            self.assertTrue(r["label_en"], r["key"])
            self.assertNotRegex(r["label_en"], r"[\u4e00-\u9fff]",
                                "英文标签里不能有汉字：%s" % r["key"])

    def test_every_row_carries_the_current_value(self):
        for r in P.assumption_rows():
            if r["key"] == "name_zh":
                continue
            self.assertEqual(r["value"], P.ASSUMPTIONS[r["key"]], r["key"])

    def test_an_unused_assumption_says_so(self):
        rows = {r["key"]: r for r in P.assumption_rows()}
        self.assertIn("sell_cost_rate", rows)
        self.assertFalse(rows["sell_cost_rate"]["applied"])
        self.assertTrue(rows["sell_cost_rate"]["why_zh"])
        self.assertTrue(rows["sell_cost_rate"]["why_en"])
        self.assertNotRegex(rows["sell_cost_rate"]["why_en"], r"[\u4e00-\u9fff]")

    def test_the_unused_assumption_really_does_not_move_the_numbers(self):
        """一手证据：把卖出端税费从 5% 改成 50%，终值一模一样。

        这条测试是"未计入"这个标注的凭据 —— 不是声明，是数字自己说的。
        """
        base = P.build_property_section("2019-01-18", horizon_years=1)
        a2 = dict(P.ASSUMPTIONS)
        a2["sell_cost_rate"] = 0.5
        other = P.build_property_section("2019-01-18", horizon_years=1, a=a2)
        self.assertAlmostEqual(base["final_diff"], other["final_diff"], places=6)

    def test_a_used_assumption_does_move_the_numbers(self):
        """对照组：真正被用到的假设，改了数字就得变。

        没有这条，上一条可能只是因为"整个模型都不动"而成立。
        """
        base = P.build_property_section("2019-01-18", horizon_years=1)
        a2 = dict(P.ASSUMPTIONS)
        a2["monthly_rent"] = P.ASSUMPTIONS["monthly_rent"] * 2
        other = P.build_property_section("2019-01-18", horizon_years=1, a=a2)
        self.assertNotAlmostEqual(base["final_diff"], other["final_diff"],
                                  places=3)

    def test_the_section_carries_the_rows(self):
        r = P.build_property_section("2026-01-01", 3)
        self.assertIn("assumption_rows", r)
        self.assertEqual(len(r["assumption_rows"]), len(P.assumption_rows()))


class TestThePropertyPanelSaysWhatPeriodAndWhichGrowth(unittest.TestCase):
    """"终值"必须有时间跨度，房价涨幅假设必须摆在明面上。

    面板以前只写"持房终值 ¥xxx"，既没说这个数覆盖哪几年、也没说房价按
    每年几个百分点涨 —— 读者只能自己脑补。而 ``scenario_note`` 里那句
    "这是外推，不是预测"更是**只存在于 report.json**，页面上从来没有出现。
    披露写在 JSON 里、读者看不见，等于没披露。
    """

    def test_the_model_settings_are_on_display(self):
        r = P.build_property_section("2019-01-18", horizon_years=3)
        rows = {x["key"]: x for x in r.get("model_rows") or []}
        self.assertIn("price_growth", rows, msg="面板没有列出房价涨幅假设")
        self.assertIn("horizon_years", rows, msg="面板没有列出投影年数")
        self.assertIn("period", rows, msg="面板没有列出投影区间")
        for row in rows.values():
            self.assertTrue(row["label_zh"] and row["label_en"], row["key"])
            self.assertNotRegex(row["label_en"], r"[\u4e00-\u9fff]")
            self.assertTrue(row["applied"], row["key"])

    def test_the_projection_period_is_the_one_that_was_computed(self):
        r = P.build_property_section("2019-01-18", horizon_years=3)
        rows = {x["key"]: x for x in r.get("model_rows") or []}
        self.assertEqual(rows["period"]["value"],
                         "%s → %s" % (r["start"], r["end"]))
        self.assertEqual(rows["horizon_years"]["value"], 3)
        self.assertEqual(rows["price_growth"]["value"], r["price_growth"])

    def test_the_price_growth_row_is_the_growth_that_was_used(self):
        """涨幅那一行不是抄来的：房价路径必须按它复利。

        改了涨幅，路径就得变 —— 否则"假设 2%"可能只是个贴上去的数字。
        """
        r = P.build_property_section("2019-01-18", horizon_years=3)
        rows = {x["key"]: x for x in r.get("model_rows") or []}
        g = rows["price_growth"]["value"]
        path = r["price_path"]
        # 房价路径按月复利（年化率折成月度），第一个月记为 0 个月
        elapsed = r["months_count"] - 1
        self.assertAlmostEqual(path[-1] / r["price0"],
                               (1.0 + g) ** (elapsed / 12.0), places=9)
        self.assertAlmostEqual(path[0], r["price0"], places=9)

    def test_changing_the_growth_or_the_horizon_moves_the_numbers(self):
        """对照组：涨幅和年数都是真在用的，不是装饰。"""
        base = P.build_property_section("2019-01-18", horizon_years=3)
        faster = P.build_property_section("2019-01-18", horizon_years=3,
                                          price_growth=0.06)
        self.assertNotAlmostEqual(base["final_house"], faster["final_house"],
                                  places=3)
        longer = P.build_property_section("2019-01-18", horizon_years=6)
        self.assertNotAlmostEqual(base["final_diff"], longer["final_diff"],
                                  places=3)

    def test_the_scenario_note_has_an_english_twin(self):
        r = P.build_property_section("2019-01-18", horizon_years=3,
                                     cash_scenario_note="持币侧按固定年化计息。",
                                     cash_scenario_note_en=(
                                         "The cash side accrues a fixed rate."))
        self.assertEqual(r["scenario_note"], "持币侧按固定年化计息。")
        self.assertEqual(r["scenario_note_en"],
                         "The cash side accrues a fixed rate.")
        self.assertNotRegex(r["scenario_note_en"], r"[\u4e00-\u9fff]")

    def test_the_extrapolation_warning_reaches_the_english_note(self):
        """Steve 情景那句"这是外推，不是预测"必须有英文孪生。

        EN 模式下读者看不到这句话，就等于把最重要的免责声明只讲给了中文读者。
        """
        src = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "src", "vlab", "report.py")
        with open(src, encoding="utf-8") as f:
            code = f.read()
        self.assertIn("cash_scenario_note_en", code)
        self.assertIn("not a forecast", code)


if __name__ == "__main__":
    unittest.main()
