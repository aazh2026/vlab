# -*- coding: utf-8 -*-
"""回归测试：把三个历史缺陷钉死 / Regression tests for the three historical bugs.

这些测试是本项目最有价值的资产。

**为什么重要？**
开发本项目期间，引擎出现过三个缺陷，每一个都足以让回测结论**完全反转**：

* BUG-1 让 2008 年的回撤变成 -90%
* BUG-2 让现金策略的年化变成 0%
* BUG-3 让 2008 年出现虚假的 -30% 单年跌幅

如果这些测试不存在，下一个人（包括未来的我）随时可能把它们改回去，
而你永远不会知道。

**如何运行**::

    python3 -m unittest discover -s tests -v

无需安装依赖，无需联网。
"""
import os
import sys
import unittest

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"),
)

from vlab import engine  # noqa: E402
from vlab import windows as W  # noqa: E402
from vlab.engine import align, backtest, const_weights, normalize_weights  # noqa: E402
from vlab.metrics import drawdown_periods, summarize  # noqa: E402


class TestBug1CalendarAlignment(unittest.TestCase):
    """BUG-1：跨市场休市日未对齐。

    A 股与美股休市日不同。若缺失报价的日子把持仓估值记为 0，
    回撤会算出荒谬的 -90%。

    修复：``align()`` 做 forward-fill，休市日沿用上一个有效价格。
    """

    def test_forward_fill_on_market_holiday(self):
        # A 股：1/2 交易、1/3 休市、1/4 交易
        series = {"A": [("2020-01-02", 100.0), ("2020-01-04", 110.0)]}
        dates = ["2020-01-02", "2020-01-03", "2020-01-04"]
        mat = align(series, dates)
        self.assertEqual(mat["A"], [100.0, 100.0, 110.0],
                         "休市日必须 forward-fill，不能归零")

    def test_pre_listing_is_none_not_zero(self):
        """上市之前必须是 None（不可投资），而不是 0（会被算成暴跌）。"""
        series = {"A": [("2020-01-04", 100.0)]}
        dates = ["2020-01-02", "2020-01-03", "2020-01-04"]
        mat = align(series, dates)
        self.assertIsNone(mat["A"][0])
        self.assertIsNone(mat["A"][1])
        self.assertEqual(mat["A"][2], 100.0)

    def test_no_artificial_drawdown_from_holiday(self):
        """端到端：只因休市导致的"价格缺失"不得产生回撤。"""
        dates = ["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"]
        series = {"A": [("2020-01-02", 100.0), ("2020-01-06", 100.0), ("2020-01-07", 100.0)]}
        mat = align(series, dates)
        res = backtest(const_weights({"A": 1.0}), mat, dates,
                       start_cash=100_000.0, fee_bps=0.0, slip_bps=0.0,
                       rebal_dates=["2020-01-02"])
        m = summarize([c["eq"] for c in res["curve"]], [c["d"] for c in res["curve"]])
        self.assertGreater(m["maxdd"], -1e-9,
                           "休市日不应造成任何回撤")


class TestBug2MoneyMarketYield(unittest.TestCase):
    """BUG-2：货币 ETF 收益蒸发。

    交易型货币基金净值恒为 100，收益以份额形式派发，价格序列里看不到。
    若不处理，"全现金"策略年化会是 0%，真实水平约 1.67%。
    """

    def test_money_market_grows(self):
        rows = [{"d": "2020-01-02", "c": 100.0},
                {"d": "2021-01-04", "c": 100.0}]
        synth = engine.synthesize_money_market(rows, apy=0.018)
        self.assertAlmostEqual(synth[0][1], 100.0, places=6)
        self.assertGreater(synth[1][1], 100.0, "一年后必须增长")
        self.assertAlmostEqual(synth[1][1], 101.8, places=3)

    def test_money_market_not_flat_in_backtest(self):
        """纯货币策略的年化应接近 1.8%，而非 0%。

        用真实密度的交易日（连续 250 个工作日）以避免年化折算失真。
        """
        import datetime as _dt
        dates: list = []
        d = _dt.date(2020, 1, 1)
        while len(dates) < 250:
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += _dt.timedelta(days=1)
        rows = [{"d": x, "c": 100.0} for x in dates]
        series = {"sh511990": engine.synthesize_money_market(rows)}
        mat = align(series, dates)
        res = backtest(const_weights({"sh511990": 1.0}), mat, dates,
                       start_cash=100_000.0, fee_bps=0.0, slip_bps=0.0,
                       rebal_dates=dates)
        m = summarize([c["eq"] for c in res["curve"]], [c["d"] for c in res["curve"]])
        self.assertGreater(m["cagr"], 0.015, "现金策略必须有接近 1.8% 的正收益")
        self.assertLess(m["cagr"], 0.025, "现金策略收益应接近 1.8% 而非暴利")


class TestBug3WeightNormalization(unittest.TestCase):
    """BUG-3：权重过度归一化（最严重）。

    早期把目标权重归一到 1，导致未上市资产的权重被挤到少数可交易资产上，
    制造出 2008 年虚假的 -30% 单年跌幅。

    修复：``normalize_weights()`` 永不把总权重放大到 1 以上；
    超额部分留在现金。
    """

    def setUp(self):
        # 资产 A 一直可交易；资产 B 从第 3 天才有价格（模拟"尚未上市"）
        self.dates = ["2020-01-01", "2020-02-01", "2020-03-01", "2020-04-01"]
        self.series = {
            "A": [("2020-01-01", 100.0), ("2020-02-01", 100.0),
                  ("2020-03-01", 100.0), ("2020-04-01", 100.0)],
            "B": [("2020-03-01", 100.0), ("2020-04-01", 100.0)],
        }
        self.mat = align(self.series, self.dates)

    def test_missing_asset_weight_stays_in_cash(self):
        """资产 B 不可投时，它的权重不得转嫁给 A。"""
        w = normalize_weights({"A": 0.5, "B": 0.5}, self.mat, 0)
        self.assertAlmostEqual(sum(w.values()), 0.5,
                               msg="总权重必须保持 0.5，剩余 0.5 留在现金")

    def test_never_exceeds_one(self):
        """即使传入权重之和 > 1，归一化后也必须 == 1。"""
        w = normalize_weights({"A": 0.8, "B": 0.8}, self.mat, 3)
        self.assertAlmostEqual(sum(w.values()), 1.0, places=9)

    def test_no_fake_crash_when_asset_not_listed(self):
        """核心回归：未上市资产不得导致暴跌。"""
        # 只买 B（尚未上市），A 不买 —— 前两天 B 不可投，资金应全在现金
        res = backtest(const_weights({"B": 1.0}), self.mat, self.dates,
                       start_cash=100_000.0, fee_bps=0.0, slip_bps=0.0,
                       rebal_dates=self.dates)
        eq = [c["eq"] for c in res["curve"]]
        m = summarize(eq, self.dates)
        self.assertGreater(m["maxdd"], -1e-9, "未上市资产不得制造回撤")
        self.assertAlmostEqual(eq[0], eq[1], places=6, msg="现金期净值必须持平")


class TestNoLookahead(unittest.TestCase):
    """通用诚实性约束：不得使用未来信息。"""

    def test_weights_fn_only_sees_past(self):
        """策略函数只能拿到当日及之前的数据。

        这里用"作弊策略"验证引擎：它在最后一天把全部资产权重改成 100%，
        如果引擎有任何未来信息泄漏，这个测试无法通过 —— 因为作弊策略
        只依赖传入的 index，不依赖未来价格。真正要防的是引擎在成交时
        使用了未来价格，这里通过记录成交价来验证。
        """
        dates = ["2020-01-01", "2020-02-01", "2020-03-01"]
        series = {"A": [("2020-01-01", 100.0), ("2020-02-01", 110.0),
                        ("2020-03-01", 120.0)]}
        mat = align(series, dates)

        def cheat(d, m, ds, i):
            return {"A": 1.0}

        res = backtest(cheat, mat, dates, start_cash=100_000.0,
                       fee_bps=0.0, slip_bps=0.0, rebal_dates=["2020-01-01"])
        buy = [t for t in res["trades"] if t["side"] == "buy"]
        self.assertEqual(len(buy), 1)
        self.assertEqual(buy[0]["px"], 100.0,
                         "必须用成交日当日价格，不能用未来价格")


class TestMetrics(unittest.TestCase):
    """指标计算的基本正确性。"""

    def test_unrecovered_drawdown_length_is_days_underwater(self):
        """未收复的回撤，长度应是"到现在为止水下多少天"。

        原先取的是 峰→谷 的天数，读起来像"这段回撤只有这么长"，
        其实它还在水下、还没结束。一段 3 天见底的下跌，若之后 7 天
        仍未收复，读者该看到 10，而不是 3。
        """
        eq = [100.0, 120.0, 60.0, 90.0, 95.0, 99.0, 101.0, 102.0,
              103.0, 104.0, 105.0]
        dates = [f"2020-01-{i + 1:02d}" for i in range(len(eq))]
        periods = drawdown_periods(eq, dates, top=5)
        self.assertEqual(len(periods), 1)
        p = periods[0]
        self.assertIsNone(p["recovery_date"])
        self.assertEqual(p["peak_date"], "2020-01-02")
        self.assertEqual(p["trough_date"], "2020-01-03")
        # 峰值在 idx 1，最后一根在 idx 10 → 水下 9 个交易日
        self.assertEqual(p["length_days"], 9,
                         msg="未收复回撤的长度应算到最后一根，而不是只算到谷底")

    def test_recovered_drawdown_length_is_peak_to_recovery(self):
        """已收复的回撤，长度是 峰→收复 的总天数（含下跌与修复）。"""
        eq = [100.0, 120.0, 60.0, 90.0, 121.0, 130.0]
        dates = [f"2020-02-{i + 1:02d}" for i in range(len(eq))]
        p = drawdown_periods(eq, dates, top=1)[0]
        self.assertEqual(p["recovery_date"], "2020-02-05")
        self.assertEqual(p["length_days"], 3)

    def test_cagr(self):
        from vlab.metrics import cagr
        self.assertAlmostEqual(cagr([100.0, 110.0], periods_per_year=1), 0.10, places=9)

    def test_max_drawdown(self):
        from vlab.metrics import max_drawdown
        dd, _ = max_drawdown([100.0, 120.0, 60.0, 130.0])
        self.assertAlmostEqual(dd, -0.5, places=9)

    def test_drawdown_series(self):
        from vlab.metrics import drawdown_series
        self.assertEqual(
            [round(x, 6) for x in drawdown_series([100.0, 120.0, 60.0, 130.0])],
            [0.0, 0.0, -0.5, 0.0],
        )

    def test_yearly_returns(self):
        from vlab.metrics import yearly_returns
        # 2019 年末 100 -> 2020 年末 110 -> 2021 年末 121 -> 2022 年末 133.1
        eq = [100.0, 110.0, 121.0, 133.1]
        ds = ["2019-12-31", "2020-12-31", "2021-12-31", "2022-12-30"]
        y = yearly_returns(eq, ds)
        # 首年无前值可用，以序列首值为基准 -> 0%
        self.assertAlmostEqual(y["2019"], 0.0, places=6)
        self.assertAlmostEqual(y["2020"], 0.10, places=6)
        self.assertAlmostEqual(y["2021"], 0.10, places=6)
        self.assertAlmostEqual(y["2022"], 0.10, places=6)

    def test_yearly_returns_chained(self):
        """年度收益必须能连乘还原总收益（从第二年起）。"""
        from vlab.metrics import yearly_returns
        eq = [100.0, 110.0, 99.0, 118.8]
        ds = ["2019-12-31", "2020-12-31", "2021-12-31", "2022-12-30"]
        y = yearly_returns(eq, ds)
        chained = 1.0
        for k in sorted(y)[1:]:
            chained *= (1.0 + y[k])
        self.assertAlmostEqual(chained * 100.0, eq[-1], places=6)

    def test_downside_deviation_uses_all_periods(self):
        """下行标准差的分母是总期数 N，不是亏损天数。

        历史缺陷：v1.1.1 之前只在负收益子集内部求样本标准差，分母是
        ``亏损天数 - 1``，导致下行标准差虚高约 1.5 倍、Sortino 被系统性压低，
        面板上出现 Sortino(0.82) < Sharpe(0.86) 这种一眼就不对的组合。
        """
        import math
        from vlab.metrics import downside_deviation

        r = [0.01, -0.02, 0.03, -0.04, 0.02]      # 5 期，2 个负收益
        expected = math.sqrt((0.02 ** 2 + 0.04 ** 2) / 5) * math.sqrt(244)
        self.assertAlmostEqual(downside_deviation(r), expected, places=12)

        # 同样的亏损，期数变多（多了几个正收益日）下行标准差必须变小：
        # 亏损天数没变，但分母 N 变大了。
        longer = r + [0.01, 0.01, 0.01]
        expected_long = math.sqrt((0.02 ** 2 + 0.04 ** 2) / 8) * math.sqrt(244)
        self.assertAlmostEqual(downside_deviation(longer), expected_long, places=12)
        self.assertLess(downside_deviation(longer), downside_deviation(r))

    def test_sortino_not_below_sharpe_when_excess_positive(self):
        """正超额收益下 Sortino 必须不低于 Sharpe。

        这是"公式写对了没"最快的自检：下行波动只统计坏的一半，
        所以它一定小于等于总波动，比值就一定会更大。
        """
        import math
        from vlab.metrics import downside_deviation, sharpe, sortino

        r = [0.012, -0.004, 0.009, -0.011, 0.015, -0.002, 0.007, 0.003]
        mean = sum(r) / len(r)
        vol = math.sqrt(sum((x - mean) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(244)
        cagr_value = 0.08
        s = sortino(cagr_value, downside_deviation(r))
        sh = sharpe(cagr_value, vol)
        self.assertGreater(s, sh)

    def test_maxdd_date_is_the_trough_not_the_peak(self):
        """maxdd_date 必须是谷底日，不是峰值日。

        历史缺陷：max_drawdown() 只返回峰值下标，summarize 直接拿它当
        maxdd_date，面板于是把"回撤起点"标成了"谷底"。窗口 A 上显示的是
        2020-02-21（峰值），真实谷底是 2020-03-23。
        """
        from vlab.metrics import max_drawdown, max_drawdown_peak_trough, summarize

        eq = [100.0, 120.0, 60.0, 90.0, 130.0]
        mdd, peak_i, trough_i = max_drawdown_peak_trough(eq)
        self.assertAlmostEqual(mdd, -0.5, places=12)
        self.assertEqual(peak_i, 1)        # 120 是回撤起点
        self.assertEqual(trough_i, 2)      # 60 是谷底
        # 兼容签名不变
        self.assertEqual(max_drawdown(eq), (mdd, peak_i))

        dates = ["2020-01-01", "2020-02-21", "2020-03-23", "2020-04-01", "2020-05-01"]
        m = summarize(eq, dates)
        self.assertEqual(m["maxdd_date"], "2020-03-23")
        self.assertEqual(m["maxdd_peak_date"], "2020-02-21")
        # 谷底日的净值必须真的是区间最低点
        self.assertEqual(eq[dates.index(m["maxdd_date"])],
                         min(eq[dates.index(m["maxdd_peak_date"]):]))

    def test_no_return_no_crash(self):
        """全为正收益时下行标准差为 0，Sortino 走保护分支返回 0。"""
        from vlab.metrics import downside_deviation, sortino
        self.assertEqual(downside_deviation([0.01, 0.02, 0.03]), 0.0)
        self.assertEqual(sortino(0.1, 0.0), 0.0)


class TestCashConservation(unittest.TestCase):
    """现金守恒：买入必须真实扣减现金。

    这是一条在重构中被真实引入过的 bug：``_rebalance()`` 里 ``cash``
    是 float，Python 按值传递，函数内 ``cash -= cost`` **不会**回写
    调用方的变量。结果是现金永远不扣减、权益虚增（实测年化 23.7%，
    而真实值是 1.8%）。

    这类 bug 靠肉眼几乎不可能发现，但一行断言就能钉死它。
    """

    def test_buy_deducts_cash(self):
        dates = ["2020-01-02", "2020-02-03"]
        series = {"A": [("2020-01-02", 100.0), ("2020-02-03", 100.0)]}
        mat = align(series, dates)
        res = backtest(const_weights({"A": 1.0}), mat, dates,
                       start_cash=100_000.0, fee_bps=0.0, slip_bps=0.0,
                       rebal_dates=["2020-01-02"])
        eq = res["curve"][0]["eq"]
        self.assertAlmostEqual(eq, 100_000.0, places=2,
                               msg="买入后总权益不应凭空增加")

    def test_full_investment_tracks_asset_price(self):
        """满仓买入后，净值必须跟住资产价格，不能凭空膨胀。"""
        dates = ["2020-01-02", "2020-02-03", "2020-03-02"]
        series = {"A": [("2020-01-02", 100.0), ("2020-02-03", 110.0),
                        ("2020-03-02", 121.0)]}
        mat = align(series, dates)
        res = backtest(const_weights({"A": 1.0}), mat, dates,
                       start_cash=100_000.0, fee_bps=0.0, slip_bps=0.0,
                       rebal_dates=["2020-01-02"])
        eq = [c["eq"] for c in res["curve"]]
        # 买入金额上限为 99.5% 现金（留出费用缓冲），剩余 0.5% 留作现金。
        # 净值 = 99500 * 1.21 + 500 = 120895
        expected = 100_000.0 * 0.995 * 1.21 + 100_000.0 * 0.005
        self.assertAlmostEqual(eq[-1], expected, delta=1.0)
        self.assertAlmostEqual(eq[0], 100_000.0, places=2)

    def test_equity_never_exceeds_hold_value(self):
        """权益不得超过“满仓持有不动”的上界（无杠杆、无凭空增益）。

        构造一个上涨序列：真实权益应当紧贴“价格涨幅 × 起始资金”，
        并且永远低于或等于持有不动的结果。
        """
        import datetime as _dt
        dates: list = []
        d = _dt.date(2020, 1, 1)
        while len(dates) < 120:
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += _dt.timedelta(days=1)
        prices = [100.0 + i * 0.1 for i in range(len(dates))]
        series = {"A": list(zip(dates, prices))}
        mat = align(series, dates)
        res = backtest(const_weights({"A": 1.0}), mat, dates,
                       start_cash=100_000.0, fee_bps=5.0, slip_bps=3.0,
                       rebal_dates=dates)
        eq = [c["eq"] for c in res["curve"]]
        hold = [100_000.0 * (p / prices[0]) for p in prices]
        for e, h in zip(eq, hold):
            self.assertLessEqual(e, h + 1e-6,
                                 msg="有交易成本时权益不得超过持有不动的上界")
        # 同时也不能低于持有不动的 95%（否则说明仓位没建立起来）
        for e, h in zip(eq, hold):
            self.assertGreater(e, h * 0.95, msg="仓位应基本建立")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestMethodologyIsComputed(unittest.TestCase):
    """方法学结论必须按当期数据现算，不能写成字面量。

    历史事实：页面曾经写死「样本内夏普 0.50 → 样本外 0.89，未见衰减」，
    而同一页的沙盒面板用当期数据算出来是 0.93 → 0.68（-0.254）。
    两个结论同时出现在一屏上 —— 对一个以"诚实回测"为卖点的项目，
    这种自相矛盾比数字本身更致命。

    写死的问题不是"以后会过期"，而是**过期了还在用 pass 的口吻陈述**。
    所以这里钉三件事：静态列表里不许再有这两条、黄金择时那条随数据变、
    切分点确实按比例切。
    """

    def test_static_list_has_no_stale_claims(self):
        from vlab import report
        titles = [m["title_zh"] for m in report.METHODOLOGY]
        self.assertNotIn("样本外验证通过", titles,
                         msg="样本外结论必须现算，不能写死")
        self.assertNotIn("费率敏感性可接受", titles,
                         msg="费率敏感性必须现算，不能写死")
        blob = "".join(m["detail_zh"] for m in report.METHODOLOGY)
        for stale in ("0.50", "0.89", "6.81", "6.69"):
            self.assertNotIn(stale, blob,
                             msg=f"残留历史字面量 {stale}")

    def test_gold_item_reads_window_metrics(self):
        from vlab import report
        win = {
            "steve": {"metrics": {"cagr": 0.0800, "maxdd": -0.0900}},
            "steve_gold": {"metrics": {"cagr": 0.0860, "maxdd": -0.0850}},
        }
        item = report._methodology_gold(win)
        self.assertIsNotNone(item)
        # 0.60 pp / 0.50 pp 都不足以算"实质改善"
        self.assertEqual(item["status"], "warn")
        self.assertIn("8.00%", item["detail_zh"])
        self.assertIn("8.60%", item["detail_zh"])
        self.assertIn("+0.60 pp", item["detail_zh"])
        self.assertIn("有限", item["title_zh"])

    def test_gold_item_passes_when_it_actually_helps(self):
        from vlab import report
        win = {
            "steve": {"metrics": {"cagr": 0.0800, "maxdd": -0.0900}},
            "steve_gold": {"metrics": {"cagr": 0.0950, "maxdd": -0.0900}},
        }
        item = report._methodology_gold(win)
        self.assertEqual(item["status"], "pass")
        self.assertIn("实质改善", item["title_zh"])

    def test_gold_item_needs_both_strategies(self):
        from vlab import report
        self.assertIsNone(report._methodology_gold({}))
        self.assertIsNone(report._methodology_gold(
            {"steve": {"metrics": {"cagr": 0.08, "maxdd": -0.09}}}))

    def test_split_stats_slices_at_ratio(self):
        from vlab import report
        dates = [f"2020-01-{i + 1:02d}" for i in range(20)]
        eq = [100.0 * (1.01 ** i) for i in range(20)]
        s = report._split_stats(eq, dates, 0.5)
        self.assertEqual(s["cut"], dates[10])
        # 单调上涨的曲线，前后两段夏普都应为正
        self.assertGreater(s["is"]["sharpe"], 0)
        self.assertGreater(s["oos"]["sharpe"], 0)


# --------------------------------------------------------------------------
# 外部静态审查（2026-11）确认成立的两个引擎缺陷
# --------------------------------------------------------------------------
class TestAllCashLiquidation(unittest.TestCase):
    """策略返回空权重 = "清仓持币"，必须真的把持仓卖掉。

    早先的 ``backtest`` 在调仓前写的是 ``if w:`` —— 空权重直接跳过调仓，
    于是持仓永远留在账上。一个"第 60 天起全现金"的策略，实测到期末
    净值仍然带着 5.54% 的涨幅（它根本没退出过）。
    """

    def _toy(self, n=120):
        import datetime as _dt
        dates = []
        d = _dt.date(2020, 1, 1)
        while len(dates) < n:
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += _dt.timedelta(days=1)
        prices = [100.0 * (1.0005 ** i) for i in range(n)]
        series = {"A": list(zip(dates, prices))}
        return dates, align(series, dates)

    def test_empty_weights_liquidate_the_position(self):
        dates, mat = self._toy()
        switch = 60

        def fn(d, m, ds, i):
            return {"A": 1.0} if i < switch else {}

        res = backtest(fn, mat, dates, start_cash=100_000.0,
                       fee_bps=0.0, slip_bps=0.0, rebal_dates=dates)
        eq = [c["eq"] for c in res["curve"]]
        # 切换当天按收盘价卖出 → 之后净值就是一笔现金，不再随资产上涨
        self.assertAlmostEqual(eq[-1], eq[switch], places=2,
                               msg="清仓之后净值不应再随标的变化")
        # 没有继续持有就没有继续赚：清仓后的净值必须远低于"一直满仓"
        self.assertLess(eq[-1], eq[switch - 1] * 1.05)

    def test_empty_weights_produce_a_sell_trade(self):
        dates, mat = self._toy()
        switch = 60

        def fn(d, m, ds, i):
            return {"A": 1.0} if i < switch else {}

        res = backtest(fn, mat, dates, start_cash=100_000.0,
                       fee_bps=0.0, slip_bps=0.0, rebal_dates=dates)
        sells = [t for t in res["trades"] if t["side"] == "sell"]
        self.assertTrue(sells, "空权重必须真的产生一笔卖出")

    def test_no_trade_cost_when_staying_in_cash(self):
        """空权重反复出现时不应反复产生交易（噪声换手）。"""
        dates, mat = self._toy()

        def fn(d, m, ds, i):
            return {"A": 1.0} if i < 60 else {}

        res = backtest(fn, mat, dates, start_cash=100_000.0,
                       fee_bps=5.0, slip_bps=3.0, rebal_dates=dates)
        sells = [t for t in res["trades"] if t["side"] == "sell"]
        self.assertEqual(len(sells), 1, "清仓只该发生一次")


class TestDustPositionConservation(unittest.TestCase):
    """卖出后剩下的"粉尘"持仓必须折现回现金，不能凭空消失。

    早先的 ``_rebalance`` 在卖出超配后写的是::

        if pos[c] * pxv < target_val * 0.001:
            del pos[c]

    残余份额被直接从账上删掉 —— 那份市值既不在持仓里，也不在现金里，
    净值凭空少一块，**资产守恒被破坏**。
    """

    def _toy(self, n=40):
        import datetime as _dt
        dates = []
        d = _dt.date(2020, 1, 1)
        while len(dates) < n:
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += _dt.timedelta(days=1)
        prices = [100.0 for _ in range(n)]
        series = {"A": list(zip(dates, prices))}
        return dates, align(series, dates)

    def test_dust_residual_is_cashed_not_vanished(self):
        dates, mat = self._toy()
        switch = 20

        def fn(d, m, ds, i):
            # 目标权重降到 0.05% —— 低于 0.1% 的"粉尘"阈值
            return {"A": 1.0} if i < switch else {"A": 0.0005}

        res = backtest(fn, mat, dates, start_cash=1_000_000.0,
                       fee_bps=0.0, slip_bps=0.0, rebal_dates=dates)
        eq = [c["eq"] for c in res["curve"]]
        # 无手续费、无价格变化 → 净值必须纹丝不动。
        # 旧实现会在这里凭空少掉 0.05% 的组合价值（约 500 元）。
        self.assertAlmostEqual(eq[switch], eq[switch - 1], places=6,
                               msg="粉尘残余被凭空抹掉了（资产不守恒）")
        self.assertAlmostEqual(eq[-1], eq[switch], places=6)

    def test_dust_liquidation_is_visible_in_trades(self):
        dates, mat = self._toy()
        switch = 20

        def fn(d, m, ds, i):
            return {"A": 1.0} if i < switch else {"A": 0.0005}

        res = backtest(fn, mat, dates, start_cash=1_000_000.0,
                       fee_bps=0.0, slip_bps=0.0, rebal_dates=dates)
        sells = [t for t in res["trades"] if t["side"] == "sell"]
        self.assertTrue(sells, "降权到粉尘级也必须真的卖出")
        # 卖出的金额要覆盖全部持仓价值（而不是只卖到目标权重）
        self.assertGreater(sells[-1]["value"], 900_000.0)

    def test_normal_reduction_keeps_the_target_position(self):
        """目标权重不小于阈值时，残余持仓应当保留（不是一律清仓）。"""
        dates, mat = self._toy()
        switch = 20

        def fn(d, m, ds, i):
            return {"A": 1.0} if i < switch else {"A": 0.5}

        res = backtest(fn, mat, dates, start_cash=1_000_000.0,
                       fee_bps=0.0, slip_bps=0.0, rebal_dates=dates)
        eq = [c["eq"] for c in res["curve"]]
        # 卖一半、留一半：总权益不变
        self.assertAlmostEqual(eq[switch], eq[switch - 1], places=6)


class TestMomentumExampleMatchesLibrary(unittest.TestCase):
    """``examples/momentum_rotation.py`` 与 ``vlab.momentum`` 必须逐权重一致。

    README 里那段"实测一个动量轮动策略"要跟
    ``vlab validate examples/momentum_rotation.py`` 的输出对得上，
    而构建期的参数搜索用的是**库里的**实现。两份代码一旦分叉，
    文档里的数字就会跟命令输出打架 —— 所以用测试锁住。
    """

    def _load_example(self):
        import importlib.util
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "examples", "momentum_rotation.py")
        spec = importlib.util.spec_from_file_location("vlab_example_momentum", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def _toy(self, n=200):
        import datetime as _dt
        from vlab import momentum as MOM
        dates = []
        d = _dt.date(2019, 1, 1)
        while len(dates) < n:
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += _dt.timedelta(days=1)
        series = {}
        for k, code in enumerate(list(MOM.RISK) + [MOM.BOND]):
            # 每只资产一条斜率不同的确定性曲线（让动量排序真的有意义）
            slope = 0.0005 * (k + 1)
            prices = [100.0 * (1.0 + slope * i + 0.01 * ((i * (k + 3)) % 7))
                      for i in range(n)]
            series[code] = list(zip(dates, prices))
        return dates, align(series, dates)

    def test_example_constants_match_the_library(self):
        from vlab import momentum as MOM
        mod = self._load_example()
        self.assertEqual(mod.RISK, MOM.RISK)
        self.assertEqual(mod.BOND, MOM.BOND)
        self.assertEqual(mod.LOOKBACK, MOM.LOOKBACK)
        self.assertEqual(mod.N_TOP, MOM.N_TOP)
        self.assertAlmostEqual(mod.BOND_W, MOM.BOND_W)

    def test_same_weights_on_synthetic_data(self):
        from vlab import momentum as MOM
        mod = self._load_example()
        dates, mat = self._toy()
        for i in (0, 59, 60, 61, 120, 199):
            a = mod.weights_fn(dates[i], mat, dates, i)
            b = MOM.weights_fn(dates[i], mat, dates, i)
            self.assertEqual(a, b, "第 %d 天两份实现给出不同权重" % i)

    def test_backtest_curves_are_identical(self):
        """两份实现跑同一段行情，净值曲线必须逐点一致。"""
        from vlab import momentum as MOM
        mod = self._load_example()
        dates, mat = self._toy()
        r1 = backtest(mod.weights_fn, mat, dates, start_cash=1_000_000.0,
                      fee_bps=5.0, slip_bps=3.0)
        r2 = backtest(MOM.weights_fn, mat, dates, start_cash=1_000_000.0,
                      fee_bps=5.0, slip_bps=3.0)
        e1 = [c["eq"] for c in r1["curve"]]
        e2 = [c["eq"] for c in r2["curve"]]
        self.assertEqual(len(e1), len(e2))
        for i, (x, y) in enumerate(zip(e1, e2)):
            self.assertAlmostEqual(x, y, places=9, msg="第 %d 天净值不同" % i)


class TestDirtyDataIsTrimmedNotFilled(unittest.TestCase):
    """脏行情必须整段丢弃，绝不前值填充。

    前复权序列在极端分红/拆分历史上会算出负价，或出现一天涨跌 300% 的
    复权伪影。填前值等于凭空造出一段"没涨没跌"的行情 —— 那是本项目最讨厌
    的那种谎话。所以脏段整段丢掉，缺口要么由指数代理补，要么诚实地空着。
    """

    maxDiff = 2000

    @staticmethod
    def _rows(pairs):
        return [{"d": d, "c": c} for d, c in pairs]

    def test_nonpositive_price_trims_the_prefix(self):
        rows = self._rows([("2020-01-02", 10.0), ("2020-01-03", 10.5),
                           ("2020-01-06", -0.11), ("2020-01-07", 11.0),
                           ("2020-01-08", 11.2)])
        out = engine._sanitize_rows(rows)
        self.assertEqual([r["d"] for r in out], ["2020-01-07", "2020-01-08"])
        self.assertTrue(all(r["c"] > 0 for r in out))

    def test_impossible_jump_trims_the_prefix(self):
        rows = self._rows([("2020-01-02", 10.0), ("2020-01-03", 10.5),
                           ("2020-01-06", 3.0),   # -71%：复权伪影
                           ("2020-01-07", 11.0), ("2020-01-08", 11.2)])
        out = engine._sanitize_rows(rows)
        self.assertEqual([r["d"] for r in out], ["2020-01-07", "2020-01-08"])

    def test_a_real_crash_is_not_trimmed(self):
        """-30% 的真实下跌要留下；只有超过 ±65% 的才当伪影。"""
        rows = self._rows([("2020-01-02", 10.0), ("2020-01-03", 7.0),
                           ("2020-01-06", 7.3)])
        out = engine._sanitize_rows(rows)
        self.assertEqual(len(out), 3)

    def test_clean_series_is_untouched(self):
        rows = self._rows([("2020-01-02", 10.0), ("2020-01-03", 10.5),
                           ("2020-01-06", 10.2)])
        out = engine._sanitize_rows(rows)
        self.assertEqual(out, rows)

    def test_non_numeric_close_is_treated_as_dirty(self):
        rows = self._rows([("2020-01-02", 10.0)])
        rows.append({"d": "2020-01-03", "c": None})
        rows.append({"d": "2020-01-06", "c": 10.4})
        out = engine._sanitize_rows(rows)
        self.assertEqual([r["d"] for r in out], ["2020-01-06"])

    def test_fetch_time_sanitizer_shares_the_same_rules(self):
        """抓取时的那一道防线与入口防线必须同口径（否则两处会漂移）。"""
        from vlab import datasource
        rows = self._rows([("2020-01-02", 10.0), ("2020-01-03", 10.5),
                           ("2020-01-06", 3.0), ("2020-01-07", 11.0),
                           ("2020-01-08", 11.2)])
        self.assertEqual(datasource.sanitize_rows(rows),
                         engine._sanitize_rows(rows))


class TestListingFactsAreComputedNotCopied(unittest.TestCase):
    """「首个交易日」这类事实必须现算，不能手抄。

    这张表手抄过一次，抄的是**早期缓存的起点**（2014-01-02 那一批）——
    既不是上市日，也不是引擎真正能用的起点。数据一刷新它就开始说谎，
    而且是那种"看起来很合理"的谎。

    三件事必须分清：
    * **原始起点** —— 行情缓存里的第一天；
    * **可用起点** —— 脏前缀裁掉、代理接上之后，引擎真正能用的第一天；
    * **备注** —— 这个标的被做过哪些手脚。
    """

    maxDiff = 2000

    def test_earliest_listing_takes_the_max_not_the_min(self):
        """「全部可投」= 最后一个上市的那个标的上市的那天（取最大值）。"""
        dates = ["2019-01-02", "2019-01-03", "2019-01-04"]
        mat = {"a": [1.0, 1.1, 1.2], "b": [None, None, 2.0]}
        self.assertEqual(W.earliest_listing(dates, mat, ["a", "b"]),
                         "2019-01-04")

    def test_earliest_listing_is_empty_when_an_asset_never_prices(self):
        """某个标的全程没有价 → 它永远不就绪，宁可说不知道。"""
        dates = ["2019-01-02", "2019-01-03"]
        mat = {"a": [1.0, 1.1], "b": [None, None]}
        self.assertEqual(W.earliest_listing(dates, mat, ["a", "b"]), "")

    def test_raw_span_reports_the_cache_and_what_was_dropped(self):
        """原始起点与"被丢掉多少天"必须都能现算出来。"""
        import json
        import tempfile
        rows = [{"d": "2020-01-02", "c": 10.0},
                {"d": "2020-01-03", "c": 10.5},
                {"d": "2020-01-06", "c": 3.0},   # 复权伪影
                {"d": "2020-01-07", "c": 11.0}]
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "sh999999.json"), "w") as fh:
                json.dump(rows, fh)
            span = engine.raw_span(td, "sh999999")
        self.assertIsNotNone(span)
        self.assertEqual(span["first"], "2020-01-02")
        self.assertEqual(span["last"], "2020-01-07")
        self.assertEqual(span["n"], 4)
        self.assertEqual(span["clean_first"], "2020-01-07")
        self.assertEqual(span["clean_n"], 1)
        self.assertEqual(span["dropped"], 3)

    def test_raw_span_is_none_for_an_unknown_code(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(engine.raw_span(td, "sh000000"))
            self.assertIsNone(engine.raw_span(td, ""))

    def test_universe_table_dates_and_notes_come_from_the_data(self):
        """表里的日期与备注必须由 proxy/data_quality 的事实推导出来。"""
        import tempfile
        from vlab import report
        px = {
            "candidates": [{"code": "sh510300", "proxy": "ixsh000300",
                            "status": "accepted", "drift": -0.0075},
                           {"code": "sh512890", "proxy": "ixsh000922",
                            "status": "rejected",
                            "reason": "相对漂移 +3.38%/年 超过门槛"}],
            "no_proxy": [{"code": "sh511990",
                          "reason": "货币 ETF：本质是现金的替代"}],
            "untrusted": [{"code": "sh510300", "trimmed_days": 633,
                           "unreconciled_years": ["2014"]}],
        }
        dq = {"assets": [{"code": "sh510300", "first": "2005-04-08",
                          "last": "2026-11-26", "n": 100},
                         {"code": "sh512890", "first": "2019-01-18",
                          "last": "2026-11-26", "n": 100},
                         {"code": "sh511990", "first": "2013-03-13",
                          "last": "2026-11-26", "n": 100}]}
        with tempfile.TemporaryDirectory() as td:
            # 调用形状必须与 build_report 里的调用**完全一致**：
            # (series, proxy, data_quality, dates, mat, data_dir)
            tbl = {r["code"]: r
                   for r in report._universe_table({}, px, dq, data_dir=td)}
        self.assertIn("sh510300", tbl)
        # 可用起点来自 data_quality（数据），不是手抄
        self.assertEqual(tbl["sh510300"]["usable_first"], "2005-04-08")
        note = tbl["sh510300"]["note"]
        self.assertIn("接 ixsh000300 代理", note)
        self.assertIn("2014", note)
        self.assertIn("对不上账", note)
        # 被拒绝的代理要写成"已拒绝"，不能混进"代理源"
        self.assertIn("不接 ixsh000922 代理", tbl["sh512890"]["note"])
        self.assertIn("无同口径代理", tbl["sh511990"]["note"])

    def test_window_a_start_equals_the_computed_anchor(self):
        """窗口 A 的起点必须等于"最后一个可投标的**真实**上市的那天"。

        ``windows.WINDOWS["A"]`` 里那个日期是手写的；这里用**真实行情**
        把它重新算一遍 —— 两者对不上，说明手抄的那个已经漂了。
        （需要本地行情缓存，没有就跳过；CI 不带 data/。）

        为什么要用真实行情而不是引擎矩阵
        --------------------------------
        引擎矩阵是**接了指数代理之后**的。上市较晚的 ETF 在里面"有价"
        是从代理指数的第一天开始的 —— 那是历史重建的起点，不是上市日。
        用它算"可投起点"，等于让"这个标的能不能投"取决于**事后**才做出的
        代理准入决定：某个代理一旦被接受，这个日期就会悄悄变成一个
        代理派生的日期，而且没人会发现。
        （第二轮外部静态审查第 7 条。）
        """
        data_dir = engine.default_data_dir()
        if not os.path.isdir(data_dir):
            self.skipTest("本地没有行情缓存（CI 不带 data/）")
        anchor, decided_by = W.investable_start(data_dir=data_dir)
        self.assertTrue(anchor, msg="算不出窗口 A 的起点")
        self.assertTrue(decided_by, msg="算不出是哪个标的决定了窗口 A 起点")
        self.assertEqual(anchor, W.WINDOWS["A"][0],
                         msg=f"窗口 A 手写的起点 {W.WINDOWS['A'][0]} 与现算的 "
                             f"{anchor} 对不上")
        # 决定起点的那个标的，**真实**首个有价日必须就是这一天
        raw = engine.load_series(semantics="investable", data_dir=data_dir)
        rdates = engine.trading_dates(raw)
        rmat = engine.align(raw, rdates)
        col = rmat.get(decided_by) or []
        first = next((rdates[i] for i, v in enumerate(col) if v is not None), "")
        self.assertEqual(first, anchor,
                         msg=f"{decided_by} 的真实首个有价日是 {first}，"
                             f"不是窗口起点 {anchor}")

    def test_the_proxy_stitched_matrix_would_give_a_different_anchor(self):
        """对照组：证明"绕开代理"这件事不是空转。

        如果拼接矩阵算出来的起点和真实行情算出来的一样，那"用真实行情"
        这个约束就毫无意义 —— 这个测试就是用来挡住那种"看起来修好了"
        的假修复。

        事实：sh510300 / sh513100 / sh518880 都接了代理，它们在拼接矩阵里的
        "首个有价日"是**代理指数**的第一天（2005-04-08 / 2001-01-02 /
        2004-11-18），比真实上市日（2015-01-05 / 2013-05-15 / 2013-07-29）
        早得多。
        """
        data_dir = engine.default_data_dir()
        if not os.path.isdir(data_dir):
            self.skipTest("本地没有行情缓存（CI 不带 data/）")
        raw = engine.load_series(semantics="investable", data_dir=data_dir)
        rdates = engine.trading_dates(raw)
        rmat = engine.align(raw, rdates)
        stitched = engine.load_series(semantics="reconstructed", data_dir=data_dir)
        sdates = engine.trading_dates(stitched)
        smat = engine.align(stitched, sdates)

        differs = []
        for code in engine.STRATEGY_CURRENT:
            rcol = rmat.get(code) or []
            scol = smat.get(code) or []
            rfirst = next((rdates[i] for i, v in enumerate(rcol) if v is not None), "")
            sfirst = next((sdates[i] for i, v in enumerate(scol) if v is not None), "")
            if rfirst and sfirst and rfirst != sfirst:
                differs.append((code, rfirst, sfirst))
        self.assertTrue(
            differs,
            msg="拼接矩阵和真实行情的首日完全一样 —— 说明缓存里已经没有代理，"
                "或者这个对照组已经失去意义（代理规则变了？）")
        # **关键断言**：接了代理的标的，真实首日必须**晚于**拼接矩阵里的首日。
        # 如果 investable_start() 哪天偷偷改回用拼接矩阵，这里立刻转红 ——
        # 否则"用真实行情"这个约束就是个没人看得见的口号（锚点今天两边
        # 恰好一样，靠比较锚点是发现不了的）。
        firsts = W.raw_first_dates(data_dir=data_dir)
        for code, raw_first, stitched_first in differs:
            self.assertEqual(
                firsts.get(code), raw_first,
                msg=f"{code} 的真实首日 {firsts.get(code)} 与现算的 {raw_first} "
                    f"对不上")
            self.assertGreater(
                raw_first, stitched_first,
                msg=f"{code} 接了代理：真实首日 {raw_first} 必须晚于拼接首日 "
                    f"{stitched_first} —— 如果不是，说明 investable_start "
                    f"用的是拼接矩阵（代理污染）")
        # 决定锚点的那个标的**没有**代理 —— 所以锚点就是真实的上市日。
        raw_anchor = W.earliest_listing(rdates, rmat, list(engine.STRATEGY_CURRENT))
        stitched_anchor = W.earliest_listing(sdates, smat, list(engine.STRATEGY_CURRENT))
        if raw_anchor == stitched_anchor:
            deciding = next((c for c in engine.STRATEGY_CURRENT
                             if firsts.get(c) == raw_anchor), None)
            self.assertTrue(deciding, msg="找不到决定锚点的标的")
            self.assertNotIn(deciding, [c for c, _r, _s in differs],
                             msg=f"决定锚点的标的 {deciding} 竟然接了代理 —— "
                                 f"锚点 {raw_anchor} 已经变成代理派生日期了")


class TestUniverseTableSignatureMatchesItsCallSite(unittest.TestCase):
    """资产池表曾因签名与调用处不一致而**静默消失**。

    ``build_report`` 捕异常后只写 ``universe_table_error``，站点照样生成，
    README 的表却在下次重建时变成空 —— 这种错只有"重建 + 检查表还在"
    才抓得住，所以这里钉死签名与调用形状。
    """

    def test_signature_takes_the_six_arguments_the_call_site_passes(self):
        import inspect
        from vlab import report as R
        params = list(inspect.signature(R._universe_table).parameters.values())
        self.assertGreaterEqual(
            len(params), 6,
            msg="_universe_table 的签名与调用处不一致（少一个参数就会静默丢表）")

    def test_builds_one_row_per_universe_asset(self):
        from vlab import report as R
        rows = R._universe_table(
            {}, {"candidates": [], "no_proxy": [], "untrusted": []},
            {"assets": []})
        self.assertEqual(len(rows), len(engine.UNIVERSE))
        self.assertEqual([r["code"] for r in rows],
                         [u[0] for u in engine.UNIVERSE])

    def test_the_call_site_and_the_signature_still_agree(self):
        """签名和调用处的**实参个数**必须同时对得上。

        只查"签名有 6 个参数"是不够的：哪天有人给调用处加了第 7 个
        实参，签名没跟着改，那个 ``TypeError`` 还是会被 except 吞成
        ``universe_table_error``，表照样悄悄消失。这里直接拿调用处的
        AST 数一遍实参，跟签名逐个对账。
        """
        import ast
        import inspect
        import textwrap
        from vlab import report as R
        tree = ast.parse(textwrap.dedent(inspect.getsource(R.build_report)))

        def _callee(node):
            if isinstance(node, ast.Name):
                return node.id
            if isinstance(node, ast.Attribute):
                return node.attr
            return None

        calls = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and _callee(n.func) == "_universe_table"]
        self.assertEqual(len(calls), 1,
                         msg="build_report 里 _universe_table 的调用点不是 1 个")
        call = calls[0]
        self.assertEqual(call.keywords, [],
                         msg="_universe_table 的调用改成了关键字传参，"
                             "对账脚本要跟着改")
        params = [p for p in inspect.signature(R._universe_table).parameters.values()
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        self.assertEqual(
            len(call.args), len(params),
            msg="build_report 调用 _universe_table 传了 %d 个实参，"
                "签名只有 %d 个 —— 多出来的那个会被 except 吞成 "
                "universe_table_error，资产池表就静默消失了"
                % (len(call.args), len(params)))


class TestAMissingAssetCannotHide(unittest.TestCase):
    """抓取不完整会**静默改变**结果 —— 这条链路必须被钉死。

    ``vlab fetch`` 半路断网 → 缓存里少几个标的 → ``load_series()`` 静默跳过
    → 引擎调仓时把没价格的标的剔掉（``normalize_weights``）→ 它的目标权重
    **变成现金** → **数字变了，而且没有任何一处会说出来**。

    这组测试钉的是"缺口必须被说出来"：

    * 诊断函数要说清每个缺口的**原因**（不只是"少了几个"）；
    * 报告里要有 ``missing_assets``；
    * 资产池表里缺的那一行要带着"缓存缺失"的备注；
    * 以及引擎那个"缺口变现金"的行为 —— 知道了它，才知道为什么必须披露。
    """

    maxDiff = 2000

    def _write_cache(self, td, code, rows):
        import json
        with open(os.path.join(td, code.replace(":", "_").replace(".", "_")
                               + ".json"), "w") as fh:
            json.dump(rows, fh)

    def _write_raw(self, td, code, text):
        with open(os.path.join(td, code.replace(":", "_").replace(".", "_")
                               + ".json"), "w") as fh:
            fh.write(text)

    def test_diagnostics_name_the_reason_for_each_kind_of_gap(self):
        """四种缺口要能分辨：没抓到 / 文件坏了 / 是空的 / 被清洗吃光了。"""
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self._write_cache(td, "sh000001", [{"d": "2020-01-02", "c": 10.0},
                                               {"d": "2020-01-03", "c": 10.5}])
            self._write_cache(td, "sh000002", [])                       # 空文件
            self._write_raw(td, "sh000003", "{oops not json")           # 坏文件
            self._write_cache(td, "sh000004", [{"d": "2020-01-02", "c": -3.0}])
            # sh000005 故意不写 —— 模拟"抓取没抓到"
            diag = engine.cache_diagnostics(
                td, codes=["sh000001", "sh000002", "sh000003", "sh000004",
                           "sh000005"])
        got = {u["code"]: u["reason"] for u in diag["unusable"]}
        self.assertNotIn("sh000001", got, msg="好文件不该被报成缺口")
        self.assertEqual(got.get("sh000002"), "empty")
        self.assertEqual(got.get("sh000003"), "unreadable")
        self.assertEqual(got.get("sh000004"), "sanitized_away")
        self.assertEqual(got.get("sh000005"), "no_cache")
        for u in diag["unusable"]:
            self.assertTrue(u.get("reason_zh"),
                            msg="每个缺口都要有一句人话说明")

    def test_the_report_says_which_assets_are_missing(self):
        """报告里必须有 ``missing_assets``，而且要说清缺的是谁。"""
        import datetime
        import tempfile
        from vlab import report

        dates = []
        d = datetime.date(2019, 1, 1)
        while len(dates) < 400:
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += datetime.timedelta(days=1)
        px = 100.0
        rows = []
        for dt in dates:
            px *= 1.0004
            rows.append((dt, px))
        series = {"sh510300": rows}

        with tempfile.TemporaryDirectory() as td:
            self._write_cache(td, "sh510300",
                              [{"d": d0, "c": c} for d0, c in rows])
            rep = report.build_report(series, data_dir=td)
        miss = rep.get("missing_assets")
        self.assertIsNotNone(miss, msg="报告里没有 missing_assets 字段")
        codes = {u["code"] for u in miss}
        self.assertNotIn("sh510300", codes,
                         msg="有缓存的标的被误报成缺口")
        self.assertIn("sh512890", codes, msg="没缓存的标的没有被报出来")
        self.assertEqual(len(codes), len(engine.UNIVERSE) - 1)

    def test_the_universe_table_marks_the_missing_row(self):
        """资产池表里缺的那一行必须写着"缓存缺失"，不能是空行。"""
        import tempfile
        from vlab import report

        with tempfile.TemporaryDirectory() as td:
            tbl = {r["code"]: r for r in report._universe_table(
                {}, {"candidates": [], "no_proxy": [], "untrusted": []},
                {"assets": []}, data_dir=td)}
        missing = [r for r in tbl.values() if r.get("missing")]
        self.assertEqual(len(missing), len(engine.UNIVERSE),
                         msg="空缓存下每个标的都该被标成缺失")
        for r in missing:
            self.assertIn("缓存缺失", r["note"],
                          msg="%s 的备注里没有说缓存缺失" % r["code"])
            self.assertIn("现金", r["note"],
                          msg="%s 的备注没说清缺口的钱去了哪" % r["code"])
            self.assertIsNone(r["usable_first"])

    def test_the_engine_turns_a_missing_weight_into_cash(self):
        """缺价的标的：权重被剔掉，**钱留在现金里**，而且不报错。

        这条行为本身没错（BUG-3 的修复就是这么定的），但它意味着"少一个
        标的 = 换一个策略"——所以缺口必须被披露，不能悄悄发生。
        """
        dates = ["2020-01-0%d" % (i + 2) for i in range(8)]
        mat = {"a": [10.0 * (1.01 ** i) for i in range(8)]}
        w = engine.const_weights({"a": 0.5, "b": 0.5})
        # 明确给一个调仓日：否则 month_ends() 只会在最后一天调仓，
        # 仓位一天都持有不到，"缺口变现金"就看不出来了。
        res = engine.backtest(w, mat, dates, cash_apy=0.0,
                              rebal_dates=["2020-01-03"])
        codes = {t["code"] for t in res["trades"]}
        self.assertEqual(codes, {"a"},
                         msg="没有价格的标的不能凭空产生交易")
        # 另一个标的那 50% 留在现金里：净值涨得比满仓少
        full = engine.backtest(engine.const_weights({"a": 1.0}), mat, dates,
                               cash_apy=0.0, rebal_dates=["2020-01-03"])
        self.assertLess(res["curve"][-1]["eq"], full["curve"][-1]["eq"],
                        msg="缺一半仓位的净值不该跑赢满仓")

    def test_the_cli_says_it_out_loud(self):
        """`vlab report` 必须**当场**点名缺了哪几个 —— 藏在报告里不算说。"""
        import argparse
        import contextlib
        import datetime
        import io
        import tempfile
        from vlab import cli

        dates = []
        d = datetime.date(2019, 1, 1)
        while len(dates) < 400:
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += datetime.timedelta(days=1)
        px = 100.0
        rows = []
        for dt in dates:
            px *= 1.0004
            rows.append((dt, px))

        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as td, \
                tempfile.TemporaryDirectory() as rd:
            self._write_cache(td, "sh510300",
                              [{"d": d0, "c": c} for d0, c in rows])
            old_data, old_res = cli.DATA_DIR, cli.RESULTS_DIR
            cli.DATA_DIR, cli.RESULTS_DIR = td, rd
            try:
                with contextlib.redirect_stdout(buf):
                    cli.cmd_report(argparse.Namespace(cash=1_000_000.0))
            finally:
                cli.DATA_DIR, cli.RESULTS_DIR = old_data, old_res
        out = buf.getvalue()
        self.assertIn("没有可用行情", out,
                      msg="CLI 没有说出缓存是残缺的：\n%s" % out[-500:])
        self.assertIn("sh512890", out,
                      msg="CLI 没有点名缺了哪个标的：\n%s" % out[-500:])
        self.assertIn("现金", out)

    def test_a_complete_cache_reports_no_gap(self):
        """完整缓存不该误报（否则这条警告很快会被当成噪音忽略）。"""
        data_dir = engine.default_data_dir()
        if not os.path.isdir(data_dir):
            self.skipTest("本地没有行情缓存（CI 不带 data/）")
        series = engine.load_series(data_dir=data_dir)
        if not series:
            self.skipTest("本地缓存是空的")
        diag = engine.cache_diagnostics(data_dir=data_dir, series=series)
        self.assertEqual(diag["unusable"], [],
                         msg="完整缓存被报成有缺口：%s" % diag["unusable"])
