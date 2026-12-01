# -*- coding: utf-8 -*-
"""自定义策略有效性检验的回归测试 / Tests for guard + validate.

为什么这些测试存在
------------------
``vlab.guard`` 和 ``vlab.validate`` 是本项目"诚实性"承诺的新载体：

* ``guard`` 把"偷看未来"从**静默的作弊**变成**响亮的错误**。
* ``validate`` 把"样本内好看"和"样本外有效"这两件事区分开。

如果这些测试不存在，下一个人随时可能把它们改回去 —— 而你永远不会知道。
这正是本项目反复强调的：缺陷即资产，测试即资产。

运行::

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

from vlab import engine, guard, validate  # noqa: E402
from vlab.engine import align, backtest, const_weights  # noqa: E402


def _toy(n=8, start=100.0, step=1.0):
    """构造一个玩具数据集：n 个交易日，价格线性上涨。

    日期按月递增（跨年也正确），保证生成的日期都合法可排序。
    """
    dates = []
    for i in range(n):
        y = 2020 + i // 12
        m = i % 12 + 1
        dates.append("%04d-%02d-01" % (y, m))
    series = {"A": [(d, start + i * step) for i, d in enumerate(dates)]}
    return dates, series


# ==========================================================================
# guard —— 防未来函数
# ==========================================================================
class TestLookAheadGuard(unittest.TestCase):
    """策略函数不得读取未来数据。"""

    def test_reading_next_day_raises(self):
        dates, series = _toy()
        mat = align(series, dates)

        def cheat(d, m, ds, i):
            return {"A": 1.0} if m["A"][i + 1] is not None else {}

        with self.assertRaises(guard.LookAheadError):
            backtest(cheat, mat, dates, start_cash=100_000.0)

    def test_negative_index_also_raises(self):
        """负索引按真实长度解析，因此 ``[-1]`` 是未来，必须拦下。"""
        dates, series = _toy()
        mat = align(series, dates)

        def cheat(d, m, ds, i):
            return {"A": 1.0} if m["A"][-1] is not None else {}

        with self.assertRaises(guard.LookAheadError):
            backtest(cheat, mat, dates, start_cash=100_000.0)

    def test_reading_current_day_is_allowed(self):
        dates, series = _toy()
        mat = align(series, dates)

        def ok(d, m, ds, i):
            return {"A": 1.0} if m["A"][i] is not None else {}

        res = backtest(ok, mat, dates, start_cash=100_000.0)
        self.assertEqual(len(res["curve"]), len(dates))

    def test_reading_past_is_allowed(self):
        """回看历史（动量类策略的基础）必须能工作。"""
        dates, series = _toy()
        mat = align(series, dates)

        def mom(d, m, ds, i):
            if i < 2:
                return {}
            a, b = m["A"][i], m["A"][i - 2]
            return {"A": 1.0} if (a is not None and b is not None and a > b) else {}

        res = backtest(mom, mat, dates, start_cash=100_000.0)
        self.assertEqual(len(res["curve"]), len(dates))

    def test_future_date_raises(self):
        dates, series = _toy()
        mat = align(series, dates)

        def cheat(d, m, ds, i):
            _ = ds[i + 1]
            return {}

        with self.assertRaises(guard.LookAheadError):
            backtest(cheat, mat, dates, start_cash=100_000.0)

    def test_error_is_index_error_subclass(self):
        """继承 IndexError 便于兼容，但语义上是诚实性违规。"""
        self.assertTrue(issubclass(guard.LookAheadError, IndexError))

    def test_view_reports_its_own_length(self):
        dates, series = _toy()
        mat = align(series, dates)
        view, dview = guard.guard_view(mat, dates, 2)
        self.assertEqual(len(view["A"]), 3)
        self.assertEqual(len(dview), 3)

    def test_view_keeps_key_set(self):
        """策略仍需知道有哪些资产可用，只是不能看未来价格。"""
        dates, series = _toy()
        mat = align(series, dates)
        view, _ = guard.guard_view(mat, dates, 1)
        self.assertIn("A", view)
        self.assertEqual(list(view.keys()), ["A"])


# ==========================================================================
# validate —— 有效性检验
# ==========================================================================
class TestHoldout(unittest.TestCase):
    """样本内 / 样本外切分。"""

    def test_split_produces_two_segments(self):
        dates, series = _toy(n=20)
        mat = align(series, dates)
        r = validate.holdout(const_weights({"A": 1.0}), mat, dates,
                             split_ratio=0.5)
        self.assertTrue(r["is"])
        self.assertTrue(r["oos"])
        self.assertGreater(r["n_is"], 0)
        self.assertGreater(r["n_oos"], 0)
        self.assertEqual(r["n_is"] + r["n_oos"], 20)

    def test_explicit_split_date_wins(self):
        """给定切分日时，样本外首日 = 第一个 >= 切分日的交易日。"""
        dates, series = _toy(n=20)
        mat = align(series, dates)
        r = validate.holdout(const_weights({"A": 1.0}), mat, dates,
                             split_date="2020-06-15")
        expected = next(d for d in dates if d >= "2020-06-15")
        self.assertEqual(r["split_date"], expected)

    def test_segments_are_contiguous_and_ordered(self):
        dates, series = _toy(n=20)
        mat = align(series, dates)
        r = validate.holdout(const_weights({"A": 1.0}), mat, dates,
                             split_ratio=0.6)
        # 样本外首日必须严格晚于样本内末日，且两段之间没有缺口：
        # 样本外首日就是完整序列里紧接样本内末日的下一个交易日。
        self.assertLess(r["is_curve"][-1]["d"], r["oos_curve"][0]["d"])
        self.assertEqual(r["n_is"] + r["n_oos"], len(dates))
        joined = r["is_curve"] + r["oos_curve"]
        self.assertEqual([c["d"] for c in joined], dates)


class TestParameterSweep(unittest.TestCase):
    """参数网格搜索 + 样本外验证。"""

    def _grid(self):
        return [{"k": 1}, {"k": 2}, {"k": 3}]

    def _factory(self):
        def make(params):
            k = params["k"]

            def fn(d, m, ds, i):
                if i < k:
                    return {}
                return {"A": 1.0}
            return fn
        return make

    def test_sweep_returns_all_rows(self):
        dates, series = _toy(n=20)
        mat = align(series, dates)
        r = validate.parameter_sweep(self._factory(), self._grid(), mat, dates)
        self.assertEqual(r["n_combos"], 3)
        self.assertEqual(len(r["rows"]), 3)

    def test_oracle_is_never_worse_than_selected(self):
        """先知基线是搜索偏差的上界，绝不可能比样本内选出的更差。"""
        dates, series = _toy(n=30)
        mat = align(series, dates)
        r = validate.parameter_sweep(self._factory(), self._grid(), mat, dates)
        self.assertGreaterEqual(r["oracle_oos_metric"], r["selected_oos_metric"])

    def test_overfit_gap_matches_definition(self):
        """overfit_gap = 先知基线 − 样本内选优（**非负**，越大越可疑）。"""
        dates, series = _toy(n=30)
        mat = align(series, dates)
        r = validate.parameter_sweep(self._factory(), self._grid(), mat, dates)
        self.assertAlmostEqual(
            r["overfit_gap"],
            r["oracle_oos_metric"] - r["selected_oos_metric"],
            places=9,
        )

    def test_overfit_gap_is_never_negative(self):
        """先知基线是上界 → 差距恒 ≥ 0。

        旧版本返回 ``selected - oracle``（恒 ≤ 0），与"越大越可疑"
        的文字自相矛盾 —— 现在必须是非负的。
        """
        dates, series = _toy(n=30)
        mat = align(series, dates)
        r = validate.parameter_sweep(self._factory(), self._grid(), mat, dates)
        self.assertGreaterEqual(r["overfit_gap"], -1e-12)

    def test_winner_count_in_range(self):
        dates, series = _toy(n=30)
        mat = align(series, dates)
        r = validate.parameter_sweep(self._factory(), self._grid(), mat, dates)
        self.assertGreaterEqual(r["oos_winners"], 0)
        self.assertLessEqual(r["oos_winners"], r["n_combos"])

    def test_selected_params_come_from_grid(self):
        dates, series = _toy(n=30)
        mat = align(series, dates)
        r = validate.parameter_sweep(self._factory(), self._grid(), mat, dates)
        self.assertIn(r["selected"], self._grid())


class TestWalkForward(unittest.TestCase):
    """滚动前推。"""

    def _factory(self):
        def make(params):
            def fn(d, m, ds, i):
                return {"A": 1.0}
            return fn
        return make

    def test_produces_folds(self):
        dates, series = _toy(n=40)
        mat = align(series, dates)
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4)
        self.assertEqual(r["n_folds"], 4)
        self.assertEqual(len(r["folds"]), 4)

    def test_each_fold_has_distinct_oos_period(self):
        dates, series = _toy(n=40)
        mat = align(series, dates)
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4)
        oos_starts = [f["oos_start"] for f in r["folds"]]
        self.assertEqual(len(set(oos_starts)), len(oos_starts))

    def test_oos_starts_after_is_ends(self):
        """样本外必须严格晚于样本内 —— 否则就不是前推了。"""
        dates, series = _toy(n=40)
        mat = align(series, dates)
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4)
        for f in r["folds"]:
            self.assertLess(f["is_end"], f["oos_start"])

    def test_the_composite_starts_at_the_starting_cash(self):
        """拼接出来的净值以**起始资金**为 1.0。

        早先的版本把每一段各自归一为 1.0 再首尾相接 —— 段与段之间会凭空
        造出跳变，累计下来是一笔**根本不存在**的盈亏（方向取决于切换那天
        是涨是跌）；而且每折都拿自己的第一天当基准，切换那天的涨跌就被
        抹掉了。
        """
        dates, series = _toy(n=40)
        mat = align(series, dates)
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4)
        curve = r["walkforward_curve"]
        self.assertTrue(curve)
        # 起点约等于 1.0（起始资金；第一笔交易的手续费会让它略低于 1）
        self.assertAlmostEqual(curve[0]["eq"], 1.0, places=2)
        # 后面的折不再从 1.0 重新开始
        for f in r["folds"][1:]:
            at = [c for c in curve if c["d"] == f["oos_start"]]
            self.assertTrue(at)
            self.assertNotAlmostEqual(at[0]["eq"], 1.0, places=4,
                                      msg="第 %d 折的起点被重新归一了" % f["fold"])

    def test_metrics_of_composite_present(self):
        dates, series = _toy(n=40)
        mat = align(series, dates)
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4)
        m = r["walkforward_metrics"]
        self.assertIn("cagr", m)
        self.assertIn("maxdd", m)


class TestWalkForwardMarketAlignment(unittest.TestCase):
    """滚动前推的样本外段必须用**它自己那一段**的行情。

    早先的版本把"完整历史矩阵"配上了"切过的日期列表"传给回测引擎，
    而引擎是按位置索引取价的 —— 于是样本外段实际用的是**全历史开头**
    那几天的价格。切得越靠后，错得越离谱。

    这组测试用一个"前段陡、后段平"的价格序列把错位钉死：
    后段几乎不涨，正确实现算出的样本外年化应当接近 0；
    错位实现会拿开头的陡价去算，年化被放大几十倍。
    """

    def _series(self, n=40):
        dates, _ = _toy(n=n)
        # 前一半每步 +1（陡），后一半几乎走平（每步 +0.01）
        prices = []
        for i in range(n):
            if i < n // 2:
                prices.append(100.0 + i)
            else:
                prices.append(100.0 + (n // 2) + 0.01 * (i - n // 2))
        return dates, {"A": list(zip(dates, prices))}

    def _factory(self):
        def make(params):
            def fn(d, m, ds, i):
                return {"A": 1.0}
            return fn
        return make

    def test_oos_segment_uses_its_own_prices(self):
        dates, series = self._series()
        mat = align(series, dates)
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4)
        last = r["folds"][-1]
        # 最后一段样本外落在"几乎走平"的后半段 → 年化应当接近 0
        self.assertLess(abs(last["oos"]["cagr"]), 0.05,
                        "样本外段拿到的不是自己那段行情（年化 %.4f）"
                        % last["oos"]["cagr"])

    def test_each_oos_segment_uses_its_own_prices(self):
        """每段样本外必须用**它自己那一段**的行情算出来。

        早先的版本把"完整历史矩阵"配上了"切过的日期列表"传给回测引擎，
        引擎按位置索引取价 —— 样本外段实际用的是**全历史开头**那几天的
        价格。现在的实现是"在完整历史上跑、但只在窗口内调仓与记账"，
        预热保住了，行情也必须没错位 —— 所以逐段核对：把每一段单独
        跑一遍（并把上一段留下的账户传进去），结果必须一致。
        """
        dates, series = self._series()
        mat = align(series, dates)
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4)
        state = None
        for f in r["folds"]:
            res = backtest(lambda d, m, ds, i: {"A": 1.0}, mat, dates,
                           initial_state=state,
                           trade_window=(f["oos_start"], f["oos_end"]))
            expected = validate._metrics(res["curve"])
            self.assertAlmostEqual(f["oos"]["cagr"], expected["cagr"],
                                   places=9,
                                   msg="第 %d 段样本外与自己那段行情不一致" % f["fold"])
            state = res["final_state"]

    def test_the_seam_is_not_a_phantom_jump(self):
        """段与段的接缝处不能凭空跳变，也不能被重新归一。

        早先的版本每段各自归一 —— 接缝处净值被强行接成一样（切换那天的
        涨跌就没了），累计下来还会造出一笔**根本不存在**的盈亏（方向取
        决于切换那天是涨是跌）。
        """
        dates, series = self._series()
        mat = align(series, dates)
        bt = {"start_cash": 1_000_000.0, "fee_bps": 0.0, "slip_bps": 0.0}
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4, **bt)
        curve = r["walkforward_curve"]
        self.assertTrue(curve)
        fold_size = 40 // 5
        cont = backtest(lambda d, m, ds, i: {"A": 1.0}, mat, dates,
                        trade_window=(dates[fold_size], dates[-1]), **bt)
        cont_eq = {c["d"]: c["eq"] for c in cont["curve"]}
        for f in r["folds"][1:]:
            idx = next(i for i, c in enumerate(curve) if c["d"] == f["oos_start"])
            before, after = curve[idx - 1]["eq"], curve[idx]["eq"]
            self.assertNotAlmostEqual(after, 1.0, places=4,
                                      msg="第 %d 折的起点被重新归一了" % f["fold"])
            prev_end = r["folds"][f["fold"] - 2]["oos_end"]
            cont_ratio = cont_eq[f["oos_start"]] / cont_eq[prev_end]
            self.assertAlmostEqual(after / before, cont_ratio, places=9,
                                   msg="接缝处偏离了连续账户")

    def test_composite_drawdown_is_not_invented(self):
        """拼接净值不该比任何一段本身更糟（早先版本累计 -27% 假亏损）。"""
        dates, series = self._series()
        mat = align(series, dates)
        r = validate.walk_forward(self._factory(), [{"k": 1}], mat, dates,
                                 n_folds=4)
        wf = r["walkforward_metrics"]
        for f in r["folds"]:
            self.assertGreaterEqual(wf["maxdd"], f["oos"]["maxdd"] - 1e-9,
                                    "复合回撤比单段还差，说明拼接造了假亏损")


class TestEvaluate(unittest.TestCase):
    """一站式报告。"""

    def test_evaluate_returns_full_and_windows(self):
        dates, series = _toy(n=40)
        mat = align(series, dates)
        r = validate.evaluate(const_weights({"A": 1.0}), mat, dates,
                              windows={"X": ("2020-01-01", "2020-01-20")})
        self.assertIn("full", r)
        self.assertIn("windows", r)
        self.assertIn("X", r["windows"])
        self.assertIn("holdout", r)


# ==========================================================================
# 回归：护栏接入后，原有策略结果不变
# ==========================================================================
class TestGuardDoesNotChangeResults(unittest.TestCase):
    """加了护栏不能改变任何已有策略的成绩。"""

    def test_constant_weight_result_unchanged(self):
        """满仓单资产、无费用时，净值应精确等于价格比值。

        末价为 ``100 + (n-1)``；这里关掉费用与滑点，才能对得上纯价格比。
        """
        n = 20
        dates, series = _toy(n)
        mat = align(series, dates)
        res = backtest(const_weights({"A": 1.0}), mat, dates,
                       start_cash=100_000.0, fee_bps=0.0, slip_bps=0.0)
        eq = [c["eq"] for c in res["curve"]]
        # 引擎建仓时留 0.5% 现金缓冲（cash * 0.995），所以终值 =
        # 0.995 仓位 × 末价 + 0.5% 现金
        expected = 0.995 * (100.0 + n - 1) + 0.005 * 100.0
        self.assertAlmostEqual(eq[-1] / eq[0], expected / 100.0, places=6)

    def test_constant_weight_with_costs_is_below_price_ratio(self):
        """加了交易成本后，成绩必然低于纯价格比 —— 成本是真实损耗。"""
        n = 20
        dates, series = _toy(n)
        mat = align(series, dates)
        res = backtest(const_weights({"A": 1.0}), mat, dates,
                       start_cash=100_000.0, fee_bps=50, slip_bps=50)
        eq = [c["eq"] for c in res["curve"]]
        self.assertLess(eq[-1] / eq[0], (100.0 + n - 1) / 100.0)

    def test_cash_never_negative(self):
        """护栏没有破坏现金守恒。"""
        dates, series = _toy(n=20)
        mat = align(series, dates)
        res = backtest(const_weights({"A": 1.0}), mat, dates,
                       start_cash=100_000.0, fee_bps=50, slip_bps=50)
        for c in res["curve"]:
            self.assertGreater(c["eq"], 0)


if __name__ == "__main__":
    unittest.main()
