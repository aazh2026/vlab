# -*- coding: utf-8 -*-
"""连续账户状态（Phase 5c）的回归测试。

为什么这些测试存在
------------------
滚动前推（``vlab.validate.walk_forward``）早先的每一折是"用该参数把
完整历史重跑一遍，再把样本外那一段切出来"。于是：

* 每折的**起始仓位**来自"该参数在全部历史里的模拟结果"，而不是上一折
  真的执行完留下来的持仓；
* 每折都拿**样本外第一天**的净值当归一化基准，于是**切换边界的第一日
  收益被凭空丢掉**。

这两件事都不会报错、不会崩溃，只会让"滚动前推"这个名字名不副实。
所以这里把它们钉死：

* 账户状态必须**进得去、出得来**（``AccountState`` → 引擎 → ``final_state``）；
* **分段跑与连续跑必须逐点一致**（INV-07）；
* 边界那一天的涨跌必须**算在里面**。

运行::

    python3 -m unittest discover -s tests -p "test_account.py"

无需安装依赖，无需联网。
"""
import os
import sys
import unittest

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"),
)

from vlab import validate  # noqa: E402
from vlab.core.account import AccountState  # noqa: E402
from vlab.core.errors import ValidationError  # noqa: E402
from vlab.engine import align, backtest  # noqa: E402

#: 零成本：这样"净值比值 = 价格比值"才成立（测边界日收益时要用）。
BT = {"start_cash": 1_000_000.0, "fee_bps": 0.0, "slip_bps": 0.0}


def _toy(n=40, start=100.0, step=1.0):
    """玩具数据：n 个"交易日"（每月一号），价格线性上涨。"""
    dates = []
    for i in range(n):
        y = 2020 + i // 12
        m = i % 12 + 1
        dates.append("%04d-%02d-01" % (y, m))
    series = {"A": [(d, start + i * step) for i, d in enumerate(dates)]}
    return dates, series


def _fn(d, m, ds, i):
    """恒定满仓 A。"""
    return {"A": 1.0}


def _factory():
    def make(params):
        return _fn
    return make


# ==========================================================================
# 一、账户状态本身
# ==========================================================================
class TestTheAccountIsAValue(unittest.TestCase):
    """账户状态是**值**：不变量在构造时就说清楚。"""

    def test_cash_and_positions_are_kept(self):
        st = AccountState(cash=1_000_000.0, positions={"sh510300": 1000.0})
        self.assertEqual(st.cash, 1_000_000.0)
        self.assertEqual(st.shares("sh510300"), 1000.0)
        self.assertEqual(st.shares("不存在"), 0.0)

    def test_negative_cash_is_refused(self):
        """负现金是欠款，不是账户。"""
        with self.assertRaises(ValidationError):
            AccountState(cash=-1.0)

    def test_a_non_finite_cash_is_refused(self):
        with self.assertRaises(ValidationError):
            AccountState(cash=float("nan"))
        with self.assertRaises(ValidationError):
            AccountState(cash=float("inf"))

    def test_negative_shares_are_refused(self):
        """负份额是卖空，不是账户。"""
        with self.assertRaises(ValidationError):
            AccountState(cash=1.0, positions={"A": -10.0})

    def test_a_non_finite_share_count_is_refused(self):
        with self.assertRaises(ValidationError):
            AccountState(cash=1.0, positions={"A": float("nan")})

    def test_zero_shares_are_not_a_position(self):
        """0 份不是持仓 —— 留着它只会让"账户里有什么"多一份噪声。"""
        st = AccountState(cash=1.0, positions={"A": 0.0})
        self.assertEqual(st.positions, {})

    def test_the_positions_mapping_is_copied(self):
        """调用方之后改原字典，不许改到这个账户。"""
        raw = {"A": 10.0}
        st = AccountState(cash=1.0, positions=raw)
        raw["A"] = 999.0
        self.assertEqual(st.shares("A"), 10.0)

    def test_it_can_be_serialised(self):
        st = AccountState(cash=1.0, positions={"A": 10.0})
        d = st.to_dict()
        self.assertEqual(d["cash"], 1.0)
        self.assertEqual(d["positions"], {"A": 10.0})

    def test_the_equity_adds_up_the_holdings(self):
        dates, series = _toy(n=3)
        mat = align(series, dates)
        st = AccountState(cash=100.0, positions={"A": 2.0})
        # 第 0 天价格 100.0 → 100 + 2*100 = 300
        self.assertAlmostEqual(st.equity(mat, 0), 300.0, places=9)
        self.assertAlmostEqual(st.position_value(mat, 0), 200.0, places=9)

    def test_a_missing_price_counts_as_zero(self):
        """当天没价的标的既不涨也不跌 —— 与回测主循环同一口径。"""
        dates, series = _toy(n=3)
        mat = align(series, dates)
        mat["A"][1] = None
        st = AccountState(cash=100.0, positions={"A": 2.0})
        self.assertAlmostEqual(st.equity(mat, 1), 100.0, places=9)


# ==========================================================================
# 二、引擎：状态进得去、出得来
# ==========================================================================
class TestTheEngineTakesAndReturnsTheAccount(unittest.TestCase):
    def test_the_initial_state_opens_the_account(self):
        """给了初始状态，就用它开仓（不是 ``start_cash``）。"""
        dates, series = _toy(n=6)
        mat = align(series, dates)
        st = AccountState(cash=500.0, positions={"A": 2.0})
        res = backtest(_fn, mat, dates, initial_state=st, fee_bps=0.0,
                       slip_bps=0.0)
        # 初始市值 = 500 + 2 * 100 = 700；净值不会因为 start_cash 而变。
        self.assertAlmostEqual(res["curve"][0]["eq"], 700.0, places=6)

    def test_the_final_state_comes_back(self):
        dates, series = _toy(n=6)
        mat = align(series, dates)
        res = backtest(_fn, mat, dates, **BT)
        st = res["final_state"]
        self.assertIsInstance(st, AccountState)
        self.assertGreater(st.cash, 0.0)
        self.assertIn("A", st.positions)

    def test_the_caller_state_is_not_modified(self):
        """引擎在自己的副本上改，不许回头改掉调用方手里的那个状态。"""
        dates, series = _toy(n=6)
        mat = align(series, dates)
        st = AccountState(cash=500.0, positions={"A": 2.0})
        backtest(_fn, mat, dates, initial_state=st, **BT)
        self.assertEqual(st.cash, 500.0)
        self.assertEqual(st.shares("A"), 2.0)

    def test_a_state_with_an_unknown_holding_is_refused(self):
        """带着行情矩阵里没有的持仓进来 —— 说得清楚，别在调仓时炸成 KeyError。"""
        dates, series = _toy(n=6)
        mat = align(series, dates)
        st = AccountState(cash=500.0, positions={"不存在": 2.0})
        with self.assertRaises(ValidationError):
            backtest(_fn, mat, dates, initial_state=st, **BT)

    def test_a_state_that_is_not_an_account_state_is_refused(self):
        dates, series = _toy(n=6)
        mat = align(series, dates)
        with self.assertRaises(ValidationError):
            backtest(_fn, mat, dates, initial_state={"cash": 1.0}, **BT)

    def test_a_backwards_window_is_refused(self):
        dates, series = _toy(n=6)
        mat = align(series, dates)
        with self.assertRaises(ValidationError):
            backtest(_fn, mat, dates, trade_window=(dates[3], dates[1]), **BT)


# ==========================================================================
# 三、窗口：只在这段里交易，但策略仍看得见完整历史
# ==========================================================================
class TestTheWindowKeepsTheWarmup(unittest.TestCase):
    def test_only_the_window_is_recorded(self):
        dates, series = _toy(n=10)
        mat = align(series, dates)
        res = backtest(_fn, mat, dates, trade_window=(dates[3], dates[6]), **BT)
        self.assertEqual([c["d"] for c in res["curve"]],
                         [dates[3], dates[4], dates[5], dates[6]])

    def test_the_strategy_still_sees_the_earlier_history(self):
        """窗口之前的行情必须还在策略视野里 —— 否则回看型策略会失去预热。"""
        dates, series = _toy(n=10)
        mat = align(series, dates)
        seen = []

        def spy(d, m, ds, i):
            seen.append((d, len(ds), ds[0]))
            return {"A": 1.0}

        backtest(spy, mat, dates, trade_window=(dates[5], dates[7]), **BT)
        self.assertTrue(seen)
        # 策略在窗口内被问到时，日期轴仍然是完整历史（从第一天开始）。
        self.assertEqual(seen[0][2], dates[0])
        self.assertGreater(seen[0][1], 3)

    def test_no_trade_outside_the_window(self):
        dates, series = _toy(n=10)
        mat = align(series, dates)
        res = backtest(_fn, mat, dates, trade_window=(dates[5], dates[7]), **BT)
        self.assertTrue(res["trades"])
        for t in res["trades"]:
            self.assertTrue(dates[5] <= t["d"] <= dates[7])


# ==========================================================================
# 四、分段与连续一致（INV-07）
# ==========================================================================
class TestTheSegmentsMatchTheContinuousRun(unittest.TestCase):
    """把历史切成两段、每段接着上一段 —— 必须和一次性连续跑逐点相同。"""

    def _segments(self):
        dates, series = _toy(n=40)
        mat = align(series, dates)
        seg1 = backtest(_fn, mat, dates, trade_window=(dates[0], dates[19]), **BT)
        seg2 = backtest(_fn, mat, dates, initial_state=seg1["final_state"],
                        trade_window=(dates[20], dates[39]), **BT)
        cont = backtest(_fn, mat, dates, **BT)
        return dates, seg1, seg2, cont

    def test_the_equity_path_is_identical(self):
        dates, seg1, seg2, cont = self._segments()
        split = seg1["curve"] + seg2["curve"]
        self.assertEqual(len(split), len(cont["curve"]))
        for a, b in zip(split, cont["curve"]):
            self.assertEqual(a["d"], b["d"])
            self.assertAlmostEqual(a["eq"], b["eq"], places=6,
                                   msg="分段与连续在 %s 上不一致" % a["d"])

    def test_the_final_account_is_identical(self):
        dates, seg1, seg2, cont = self._segments()
        self.assertAlmostEqual(seg2["final_state"].cash,
                               cont["final_state"].cash, places=6)
        self.assertEqual(set(seg2["final_state"].positions.keys()),
                         set(cont["final_state"].positions.keys()))
        for code, qty in cont["final_state"].positions.items():
            self.assertAlmostEqual(seg2["final_state"].shares(code), qty, places=6)

    def test_the_boundary_day_return_is_not_lost(self):
        """边界那天的涨跌必须算在里面（份额是带过去的）。

        早先的版本每段各自归一 —— 段与段的接缝处，净值被**强行接成一样**，
        切换那天的涨跌就没了。现在它必须和连续跑在同一处**完全一致**，
        而且**不为 1**（不为 1 就说明那天真的涨了跌了）。
        """
        dates, seg1, seg2, cont = self._segments()
        last = seg1["curve"][-1]["eq"]
        first = seg2["curve"][0]["eq"]
        # 连续跑里同一天的比值
        cont_eq = {c["d"]: c["eq"] for c in cont["curve"]}
        cont_ratio = (cont_eq[dates[20]] / cont_eq[dates[19]])
        self.assertAlmostEqual(first / last, cont_ratio, places=9,
                               msg="边界日的收益和连续跑对不上")
        self.assertNotAlmostEqual(first / last, 1.0, places=6,
                                   msg="边界日的涨跌被归一化抹掉了")


# ==========================================================================
# 五、滚动前推：一个账户从头走到尾
# ==========================================================================
class TestTheWalkForwardIsOneAccount(unittest.TestCase):
    def _walk(self, **kw):
        dates, series = _toy(n=40)
        mat = align(series, dates)
        r = validate.walk_forward(_factory(), [{"k": 1}], mat, dates,
                                   n_folds=4, **BT, **kw)
        return dates, mat, r

    def test_the_composite_is_one_account_path(self):
        """拼出来的净值 = 同一个账户在样本外整段上的净值。"""
        dates, mat, r = self._walk()
        fold_size = 40 // 5
        cont = backtest(_fn, mat, dates,
                        trade_window=(dates[fold_size], dates[-1]), **BT)
        curve = r["walkforward_curve"]
        self.assertEqual(len(curve), len(cont["curve"]))
        for a, b in zip(curve, cont["curve"]):
            self.assertEqual(a["d"], b["d"])
            self.assertAlmostEqual(a["eq"], b["eq"] / BT["start_cash"], places=6,
                                   msg="拼接点在 %s 上偏离了连续账户" % a["d"])

    def test_each_fold_hands_the_account_to_the_next(self):
        """第二折必须从第一折真的执行完的持仓与现金开始。"""
        dates, mat, r = self._walk()
        f1, f2 = r["folds"][0], r["folds"][1]
        state = AccountState(cash=f1["end_cash"], positions=f1["end_positions"])
        res = backtest(_fn, mat, dates, initial_state=state,
                       trade_window=(f2["oos_start"], f2["oos_end"]), **BT)
        seg = [c for c in r["walkforward_curve"]
               if f2["oos_start"] <= c["d"] <= f2["oos_end"]]
        self.assertEqual(len(seg), len(res["curve"]))
        for a, b in zip(res["curve"], seg):
            self.assertAlmostEqual(a["eq"] / BT["start_cash"], b["eq"], places=9)

    def test_the_second_fold_is_not_a_slice_of_a_full_history_run(self):
        """早先的实现把第二折当成"完整历史重跑后切出来"的一段 —— 现在必须不同。"""
        dates, mat, r = self._walk()
        f2 = r["folds"][1]
        full = backtest(_fn, mat, dates, **BT)
        full_seg = [c for c in full["curve"]
                    if f2["oos_start"] <= c["d"] <= f2["oos_end"]]
        seg = [c for c in r["walkforward_curve"]
               if f2["oos_start"] <= c["d"] <= f2["oos_end"]]
        self.assertTrue(full_seg and seg)
        self.assertNotAlmostEqual(seg[0]["eq"],
                                   full_seg[0]["eq"] / BT["start_cash"], places=6,
                                   msg="第二折还带着'用样本内历史模拟出来的仓位'")

    def test_the_boundary_day_return_is_counted(self):
        """切换那天的涨跌要算在净值里（早先版本把它抹平了）。"""
        dates, mat, r = self._walk()
        curve = r["walkforward_curve"]
        f1, f2 = r["folds"][0], r["folds"][1]
        idx = next(i for i, c in enumerate(curve) if c["d"] == f2["oos_start"])
        before = curve[idx - 1]["eq"]
        after = curve[idx]["eq"]
        self.assertNotAlmostEqual(after / before, 1.0, places=6,
                                   msg="切换那天的涨跌被归一化抹掉了")
        # 与连续跑在同一处的比值一致（账户是同一个）。
        cont = backtest(_fn, mat, dates,
                        trade_window=(dates[40 // 5], dates[-1]), **BT)
        cont_eq = {c["d"]: c["eq"] for c in cont["curve"]}
        cont_ratio = cont_eq[f2["oos_start"]] / cont_eq[f1["oos_end"]]
        self.assertAlmostEqual(after / before, cont_ratio, places=9)

    def test_the_first_fold_starts_with_cash_only(self):
        """第一折是"刚开户"：只有现金，没有从样本内继承来的仓位。"""
        dates, mat, r = self._walk()
        curve = r["walkforward_curve"]
        # 起点约等于 1.0（起始资金），而不是"样本内模拟出来的净值"。
        self.assertAlmostEqual(curve[0]["eq"], 1.0, places=2)

    def test_the_curve_is_not_reset_at_every_fold(self):
        """每折都从 1.0 重新开始 —— 那是旧版本的毛病。"""
        dates, mat, r = self._walk()
        curve = r["walkforward_curve"]
        for f in r["folds"][1:]:
            at = [c for c in curve if c["d"] == f["oos_start"]]
            self.assertTrue(at)
            self.assertNotAlmostEqual(at[0]["eq"], 1.0, places=4,
                                      msg="第 %d 折的起点被归一成了 1.0" % f["fold"])


if __name__ == "__main__":
    unittest.main()
