# -*- coding: utf-8 -*-
"""时间一致性：历史怎么截，账都不能变。

这一组测试钉住三件事，全都是"时间"惹的祸：

1. **月末按日历判断** —— 序列的最后一天不算月末。历史截断在哪里，
   已经发生的交易不能跟着变。
2. **窗口右端 = 最新可得交易日** —— 写死一个结束日会让最后一个
   交易日被悄悄丢掉，而且标签里的年份从此开始漂移。
3. **前缀不变性** —— 同一份日历下，截断历史再跑，已发生的交易与
   净值必须逐笔逐点一致。

**为什么单独一个文件**：这些是**跨模块**的约定（engine / windows /
sandbox / validate），塞进任何一个单模块的测试文件里都看不到全貌。

**如何运行**::

    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab import engine, sandbox, windows as W  # noqa: E402


class TestMonthEndsFollowTheCalendar(unittest.TestCase):
    """月末必须按**日历**判断，不能按被截断的序列判断。"""

    def setUp(self):
        self.calendar = [
            "2020-01-02", "2020-01-31", "2020-02-14", "2020-02-28",
            "2020-03-13", "2020-03-31", "2020-04-15",
        ]

    def test_a_real_month_end_is_a_month_end(self):
        rd = engine.month_ends(self.calendar, self.calendar)
        self.assertEqual(set(rd), {"2020-01-31", "2020-02-28", "2020-03-31"})

    def test_the_last_day_of_the_sequence_is_not_a_month_end(self):
        """序列最后一天只是"数据到这里为止"。

        早先的实现把它无条件当月末，于是"抓取进度到哪一天"会改写
        已经发生的交易 —— 同一段历史，换一天抓，答案就不一样。
        序列停在 2020-02-28（真月末）时，没有日历就没有证据说它
        真是月末。
        """
        rd = engine.month_ends(self.calendar[:4])
        self.assertEqual(set(rd), {"2020-01-31"})
        self.assertNotIn("2020-02-28", rd)

    def test_the_calendar_can_confirm_the_last_day_is_a_month_end(self):
        """给了日历就能确认末段那个日期是不是月末 —— 这正是"日历"的用处。"""
        rd = engine.month_ends(self.calendar[:4], self.calendar)
        self.assertEqual(set(rd), {"2020-01-31", "2020-02-28"})

    def test_a_month_end_outside_the_range_is_not_counted(self):
        rd = engine.month_ends(self.calendar[:3], self.calendar)
        self.assertEqual(set(rd), {"2020-01-31"})
        self.assertNotIn("2020-02-28", rd)

    def test_without_a_calendar_the_sequence_itself_is_the_calendar(self):
        """没给日历时退化成"按序列判断"，但最后一天仍不算月末。"""
        rd = engine.month_ends(self.calendar[:4])
        self.assertEqual(set(rd), {"2020-01-31"})

    def test_truncating_to_mid_month_invents_nothing(self):
        truncated = self.calendar[:3]      # 停在 2020-02-14
        rd = engine.month_ends(truncated, self.calendar)
        self.assertEqual(set(rd), {"2020-01-31"})
        self.assertNotIn("2020-02-14", rd)


class TestPrefixInvariance(unittest.TestCase):
    """截断历史不得改写已经发生的交易与净值。"""

    def setUp(self):
        self.calendar = [
            "2020-01-02", "2020-01-31", "2020-02-14", "2020-02-28",
            "2020-03-13", "2020-03-31", "2020-04-15",
        ]

    def _mat(self, dates):
        """两个乱走的标的 —— 权重会漂移，调仓才会真的产生交易。

        单资产满仓时仓位永不偏离目标，调仓日变了也看不出差别 ——
        那种测试是**空转**的。
        """
        return {
            "A": [100.0 + (i * 37 % 60) for i in range(len(dates))],
            "B": [100.0 + (i * 11 % 40) for i in range(len(dates))],
        }

    def _key(self, t):
        return (t["d"], t["code"], t["side"], round(t["px"], 8),
                round(t["value"], 6))

    def test_trades_in_the_overlapping_range_are_identical(self):
        full_dates = self.calendar[:6]
        truncated = self.calendar[:5]
        w = engine.const_weights({"A": 0.5, "B": 0.5})

        full = engine.backtest(w, self._mat(full_dates), full_dates,
                               calendar=self.calendar)
        cut = engine.backtest(w, self._mat(truncated), truncated,
                              calendar=self.calendar)

        cut_trades = [self._key(t) for t in cut["trades"]]
        full_trades = [self._key(t) for t in full["trades"]
                       if t["d"] in truncated]
        self.assertTrue(cut_trades, msg="截断段里至少要有一笔交易可比较")
        self.assertEqual(cut_trades, full_trades,
                         msg="历史截断改变了已经发生的交易")

    def test_equity_curve_in_the_overlapping_range_is_identical(self):
        full_dates = self.calendar[:6]
        truncated = self.calendar[:5]
        w = engine.const_weights({"A": 0.5, "B": 0.5})

        full = engine.backtest(w, self._mat(full_dates), full_dates,
                               calendar=self.calendar)
        cut = engine.backtest(w, self._mat(truncated), truncated,
                              calendar=self.calendar)

        cut_eq = {c["d"]: c["eq"] for c in cut["curve"]}
        checked = 0
        for c in full["curve"]:
            if c["d"] in cut_eq:
                checked += 1
                self.assertAlmostEqual(c["eq"], cut_eq[c["d"]], places=8,
                                       msg=f"净值在 {c['d']} 被历史截断改写了")
        self.assertGreaterEqual(checked, 4, msg="重叠区间太短，测不出东西")

    def test_without_the_calendar_the_month_end_trade_disappears(self):
        """对照组：不传日历时，停在月末的那次调仓会**凭空消失**。

        这条不是"测功能"，是**证明这条守卫不是空转**的对照组：
        截断段正好停在 2020-02-28（真月末），传日历 → 那次交易在；
        不传日历 → 最后一天不算月末，那次交易没了。
        """
        full_dates = self.calendar[:6]
        truncated = self.calendar[:4]        # 正好停在 2020-02-28
        w = engine.const_weights({"A": 0.5, "B": 0.5})

        full = engine.backtest(w, self._mat(full_dates), full_dates,
                               calendar=self.calendar)
        with_cal = engine.backtest(w, self._mat(truncated), truncated,
                                   calendar=self.calendar)
        no_cal = engine.backtest(w, self._mat(truncated), truncated)

        full_trades = [self._key(t) for t in full["trades"]
                       if t["d"] in truncated]
        cal_trades = [self._key(t) for t in with_cal["trades"]]
        no_cal_trades = [self._key(t) for t in no_cal["trades"]]

        self.assertEqual(cal_trades, full_trades,
                         msg="传了日历，截断段的交易必须与完整历史一致")
        self.assertNotEqual(no_cal_trades, full_trades,
                            msg="不传日历时月末交易应当消失（对照组失效）")
        self.assertNotIn("2020-02-28", {t["d"] for t in no_cal["trades"]})


class TestWindowRightEdgeIsNotHardcoded(unittest.TestCase):
    """窗口右端 = 最新可得交易日，不是手写的一个日期。"""

    def test_window_end_is_empty_so_it_means_to_date(self):
        for key in W.WINDOWS:
            self.assertEqual(W.WINDOWS[key][1], "",
                             msg=f"窗口 {key} 的结束日又被写死了")

    def test_bounds_with_dates_end_at_the_latest_trading_day(self):
        dates = ["2019-01-18", "2020-06-30", "2026-11-27"]
        for key in W.WINDOWS:
            lo, hi = W.window_bounds(key, dates)
            self.assertEqual(hi, dates[-1],
                             msg=f"窗口 {key} 的右端没有跟到最新交易日")
            self.assertEqual(lo, W.WINDOWS[key][0])

    def test_bounds_without_dates_fall_back_to_the_stored_end(self):
        for key in W.WINDOWS:
            lo, hi = W.window_bounds(key)
            self.assertEqual(lo, W.WINDOWS[key][0])
            self.assertEqual(hi, W.WINDOWS[key][1])

    def test_slice_window_keeps_the_last_trading_day(self):
        """切片必须包含最后一个交易日 —— 写死结束日会把它丢掉。"""
        dates = ["2019-01-18", "2020-06-30", "2026-11-26", "2026-11-27"]
        mat = {c: [1.0] * len(dates) for c in ("A", "B")}
        D, M_ = W.slice_window(dates, mat, "A")
        self.assertIn("2026-11-27", D)
        self.assertEqual(D[-1], "2026-11-27")
        self.assertEqual(len(M_["A"]), len(D))


class TestSandboxUsesTheFullCalendar(unittest.TestCase):
    """沙盒必须把**完整交易日历**传下去，不能用窗口切片当日历。"""

    def test_rebal_dates_accept_a_calendar(self):
        dates = ["2020-01-31", "2020-02-28", "2020-03-31"]
        calendar = dates + ["2020-04-30"]
        rd = sandbox._rebal_dates("monthly", dates, calendar)
        self.assertEqual(len(rd), 3)
        rd_no_cal = sandbox._rebal_dates("monthly", dates)
        self.assertEqual(len(rd_no_cal), 2)


if __name__ == "__main__":
    unittest.main()
