# -*- coding: utf-8 -*-
"""策略决策契约（Phase 5b）。

第二轮外部审查带进来的第二件事：**显式策略决策契约**。

过去策略函数的返回值只有一种含义（"目标权重"），引擎里那一行是::

    w = normalize_weights(weights_fn(d, mview, dview, i) or {}, mat, i)

那个 ``or {}`` 把三件不同的事压成了同一件：

* 返回 ``{}`` —— "我要清仓"（**明确**的清仓）
* 返回 ``None`` —— "我还没想好 / 数据不够"（**不确定**）
* 忘了写 ``return`` —— 于是"忘了"也被当成"我要清仓"

审查给的证据是：返回 ``None`` 的策略与返回 ``{}`` 的策略**结果完全
相同**（净值 ``[1000000.0]*4``、零交易）—— 也就是说，"我还没想好"
在引擎里等于"我要清仓"。后两种不是第一种。

这一组测试钉住：

* **每个动作有自己的名字**：不动 / 再平衡 / 清仓；
* **一个名字只挂一种量纲**：REBALANCE 必须带权重，HOLD 与 LIQUIDATE
  必须不带；
* **None 不再被接受**：引擎不替用户猜"还没想好"还是"忘了写"；
* **旧写法仍能跑**（一个版本，带 FutureWarning），数字不变。

合成数据，不依赖本地行情缓存。
"""

import os
import sys
import unittest
import warnings

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"),
)

from vlab import engine, strategies  # noqa: E402
from vlab.core.decision import (  # noqa: E402
    DECISION_HOLD,
    DECISION_LIQUIDATE,
    DECISION_REBALANCE,
    StrategyDecision,
    to_decision,
)
from vlab.core.errors import ValidationError  # noqa: E402


def _dates(n: int, start: str = "2024-01-01"):
    from datetime import date, timedelta
    first = date(*[int(x) for x in start.split("-")])
    return [(first + timedelta(days=i)).isoformat() for i in range(n)]


def _mat(n: int = 6, a0: float = 10.0):
    """两只资产，每天都涨价。"""
    return {
        "sh510300": [a0 + i for i in range(n)],
        "sh510880": [20.0 + 2 * i for i in range(n)],
    }


class TestTheThreeActionsAreDistinct(unittest.TestCase):
    """三种动作，各自有名。"""

    def test_the_three_actions_exist(self):
        self.assertEqual(
            (DECISION_HOLD, DECISION_REBALANCE, DECISION_LIQUIDATE),
            ("hold", "rebalance", "liquidate"))

    def test_hold_carries_no_weights(self):
        d = StrategyDecision.hold()
        self.assertEqual(d.action, DECISION_HOLD)
        self.assertEqual(d.weights, {})

    def test_rebalance_carries_the_weights(self):
        d = StrategyDecision.rebalance({"sh510300": 0.6})
        self.assertEqual(d.action, DECISION_REBALANCE)
        self.assertEqual(d.weights, {"sh510300": 0.6})

    def test_liquidate_carries_no_weights(self):
        d = StrategyDecision.liquidate()
        self.assertEqual(d.action, DECISION_LIQUIDATE)
        self.assertEqual(d.weights, {})

    def test_the_reason_does_not_change_the_identity(self):
        """理由是给人看的，不是决定的一部分。"""
        a = StrategyDecision.rebalance({"sh510300": 0.6}, reason="甲")
        b = StrategyDecision.rebalance({"sh510300": 0.6}, reason="乙")
        self.assertEqual(a, b)

    def test_the_weights_are_copied(self):
        raw = {"sh510300": 0.6}
        d = StrategyDecision.rebalance(raw)
        raw["sh510300"] = 0.99
        self.assertEqual(d.weights, {"sh510300": 0.6})


class TestOneNameOneMeaning(unittest.TestCase):
    """一个名字只挂一种量纲。"""

    def test_a_rebalance_without_weights_is_refused(self):
        with self.assertRaises(ValidationError) as ctx:
            StrategyDecision.rebalance({})
        self.assertIn("LIQUIDATE", str(ctx.exception))

    def test_a_hold_with_weights_is_refused(self):
        with self.assertRaises(ValidationError):
            StrategyDecision(DECISION_HOLD, {"sh510300": 1.0})

    def test_a_liquidate_with_weights_is_refused(self):
        with self.assertRaises(ValidationError):
            StrategyDecision(DECISION_LIQUIDATE, {"sh510300": 1.0})

    def test_an_unknown_action_is_refused(self):
        with self.assertRaises(ValidationError) as ctx:
            StrategyDecision("sell_everything", {})
        self.assertIn("sell_everything", str(ctx.exception))

    def test_a_weight_that_is_not_a_number_is_refused(self):
        with self.assertRaises(ValidationError):
            StrategyDecision.rebalance({"sh510300": "六成"})

    def test_a_weight_that_is_not_finite_is_refused(self):
        with self.assertRaises(ValidationError):
            StrategyDecision.rebalance({"sh510300": float("nan")})
        with self.assertRaises(ValidationError):
            StrategyDecision.rebalance({"sh510300": float("inf")})

    def test_a_weight_key_must_be_a_code(self):
        with self.assertRaises(ValidationError):
            StrategyDecision.rebalance({510300: 1.0})


class TestTheTranslationIsHonest(unittest.TestCase):
    """返回值 → 决定，这层翻译不许替用户猜。"""

    def test_a_decision_passes_through(self):
        d = StrategyDecision.hold()
        self.assertIs(to_decision(d), d)

    def test_none_is_refused(self):
        """None 同时可能是"还没想好"和"忘了写 return"。"""
        with self.assertRaises(ValidationError) as ctx:
            to_decision(None, where="测试")
        self.assertIn("None", str(ctx.exception))
        self.assertIn("hold", str(ctx.exception))

    def test_the_old_dictionary_still_works_but_warns(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            d = to_decision({"sh510300": 0.5})
        self.assertEqual(d.action, DECISION_REBALANCE)
        self.assertEqual(d.weights, {"sh510300": 0.5})
        self.assertTrue(any(issubclass(w.category, FutureWarning)
                            for w in caught))

    def test_the_old_empty_dictionary_still_means_liquidate(self):
        """旧口径：空字典 = 清仓。数字不能变。"""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            d = to_decision({})
        self.assertEqual(d.action, DECISION_LIQUIDATE)

    def test_something_else_is_refused(self):
        with self.assertRaises(ValidationError):
            to_decision(42)
        with self.assertRaises(ValidationError):
            to_decision("sh510300")


class TestTheEngineObeysTheDecision(unittest.TestCase):
    """引擎按决定做事。"""

    def test_a_hold_leaves_the_portfolio_alone(self):
        """HOLD：不成交，净值就是现金（利息照算，那不是交易）。"""
        dates = _dates(6)
        res = engine.backtest(lambda d, m, ds, i: StrategyDecision.hold(),
                              _mat(6), dates, start_cash=1_000_000.0,
                              rebal_dates=[dates[0], dates[3]])
        self.assertEqual(res["trades"], [])
        self.assertEqual([c["eq"] for c in res["curve"]],
                         [1_000_000.0] * 6)
        self.assertEqual(res["decision_counts"][DECISION_HOLD], 2)

    def test_a_hold_after_a_buy_keeps_the_position(self):
        """先买后不动：持仓留着，不会被"顺手"清掉。"""
        dates = _dates(6)
        state = {"n": 0}

        def fn(d, m, ds, i):
            state["n"] += 1
            if state["n"] == 1:
                return StrategyDecision.rebalance({"sh510300": 1.0})
            return StrategyDecision.hold()

        res = engine.backtest(fn, _mat(6), dates, start_cash=1_000_000.0,
                              rebal_dates=[dates[0], dates[3]])
        buys = [t for t in res["trades"] if t.get("side") == "buy"]
        sells = [t for t in res["trades"] if t.get("side") == "sell"]
        self.assertEqual(len(buys), 1)
        # **关键**：一次卖都没有。净值比现金高是不够的 ——
        # 涨上去的行情里，"卖了"和"拿着"最后都赚钱，必须看**成交记录**。
        self.assertEqual(sells, [])
        self.assertEqual(res["decision_counts"][DECISION_HOLD], 1)
        self.assertEqual(res["decision_counts"][DECISION_REBALANCE], 1)
        # 净值必须与"买了就再不动"的参照曲线**逐点相同**。
        ref = engine.backtest(
            lambda d, m, ds, i: StrategyDecision.rebalance({"sh510300": 1.0}),
            _mat(6), dates, start_cash=1_000_000.0, rebal_dates=[dates[0]])
        self.assertEqual([c["eq"] for c in res["curve"]],
                         [c["eq"] for c in ref["curve"]])

    def test_hold_and_liquidate_are_not_the_same_thing(self):
        """同一个持仓，"不动"与"清仓"必须给出不同的净值曲线。

        这条是整组测试里最硬的一条：如果引擎把 HOLD 当成清仓
        （或者反过来），两条曲线会一模一样，而单看任何一条都"正常"。
        """
        dates = _dates(6)

        def make(action):
            state = {"n": 0}

            def fn(d, m, ds, i):
                state["n"] += 1
                if state["n"] == 1:
                    return StrategyDecision.rebalance({"sh510300": 1.0})
                return action()

            return fn

        held = engine.backtest(make(StrategyDecision.hold), _mat(6), dates,
                               start_cash=1_000_000.0,
                               rebal_dates=[dates[0], dates[3]])
        sold = engine.backtest(make(StrategyDecision.liquidate), _mat(6), dates,
                               start_cash=1_000_000.0,
                               rebal_dates=[dates[0], dates[3]])
        self.assertNotEqual([c["eq"] for c in held["curve"]],
                            [c["eq"] for c in sold["curve"]])
        self.assertEqual([t["side"] for t in sold["trades"]],
                         ["buy", "sell"])
        self.assertEqual([t["side"] for t in held["trades"]], ["buy"])

    def test_a_liquidate_sells_everything(self):
        dates = _dates(6)
        state = {"n": 0}

        def fn(d, m, ds, i):
            state["n"] += 1
            if state["n"] == 1:
                return StrategyDecision.rebalance({"sh510300": 1.0})
            return StrategyDecision.liquidate()

        res = engine.backtest(fn, _mat(6), dates, start_cash=1_000_000.0,
                              rebal_dates=[dates[0], dates[3]])
        sells = [t for t in res["trades"] if t.get("side") == "sell"]
        self.assertTrue(sells)
        self.assertEqual(res["decision_counts"][DECISION_LIQUIDATE], 1)

    def test_the_old_dictionary_still_moves_the_money(self):
        """旧写法还能跑，且数字与新写法一致。"""
        dates = _dates(6)
        old = engine.backtest(lambda d, m, ds, i: {"sh510300": 1.0},
                              _mat(6), dates, start_cash=1_000_000.0,
                              rebal_dates=[dates[0]])
        new = engine.backtest(
            lambda d, m, ds, i: StrategyDecision.rebalance({"sh510300": 1.0}),
            _mat(6), dates, start_cash=1_000_000.0, rebal_dates=[dates[0]])
        self.assertEqual([c["eq"] for c in old["curve"]],
                         [c["eq"] for c in new["curve"]])

    def test_a_none_returning_strategy_is_refused(self):
        """审查给的证据：None 与 {} 结果完全相同（= 清仓）。现在必须报错。"""
        dates = _dates(4)
        with self.assertRaises(ValidationError) as ctx:
            engine.backtest(lambda d, m, ds, i: None, _mat(4), dates,
                            start_cash=1_000_000.0, rebal_dates=[dates[0]])
        self.assertIn("None", str(ctx.exception))

    def test_the_decisions_are_counted(self):
        dates = _dates(4)
        res = engine.backtest(
            lambda d, m, ds, i: StrategyDecision.rebalance({"sh510300": 1.0}),
            _mat(4), dates, start_cash=1_000_000.0, rebal_dates=[dates[0]])
        self.assertEqual(res["decision_counts"],
                         {DECISION_HOLD: 0, DECISION_REBALANCE: 1,
                          DECISION_LIQUIDATE: 0})


class TestTheBuiltInStrategiesSpeakTheContract(unittest.TestCase):
    """库里的策略都必须说人话。"""

    def test_every_registered_strategy_returns_a_decision(self):
        for key, strat in strategies.STRATEGIES.items():
            decision = strat.fn("2024-01-01", _mat(3), _dates(3), 0)
            self.assertIsInstance(decision, StrategyDecision, key)

    def test_the_gold_timing_strategy_stays_a_rebalance(self):
        """黄金那一档归零 ≠ 清仓：其余资产照常持有。"""
        mat = _mat(3)
        mat["sh518880"] = [3500.0, 3500.0, 3500.0]
        decision = strategies.steve_gold_timing("2024-01-01", mat, _dates(3), 0)
        self.assertEqual(decision.action, DECISION_REBALANCE)
        self.assertIn("sh518880", decision.weights)

    def test_the_constant_weights_helper_speaks_the_contract(self):
        decision = engine.const_weights({"sh510300": 1.0})(
            "2024-01-01", _mat(3), _dates(3), 0)
        self.assertEqual(decision.action, DECISION_REBALANCE)
        empty = engine.const_weights({})("2024-01-01", _mat(3), _dates(3), 0)
        self.assertEqual(empty.action, DECISION_LIQUIDATE)


class TestTheWarmUpNoLongerLiquidates(unittest.TestCase):
    """预热期不再"顺手清仓"。"""

    def test_a_warm_up_strategy_holds_instead_of_liquidating(self):
        """动量策略预热期返回 hold —— 审查点名的那个坑。"""
        from vlab import momentum

        fn = momentum.make_weights_fn(lookback=3)
        dates = _dates(6)
        res = engine.backtest(fn, _mat(6), dates, start_cash=1_000_000.0,
                              rebal_dates=list(dates))
        self.assertEqual(res["decision_counts"][DECISION_HOLD], 3)
        self.assertEqual(res["decision_counts"][DECISION_REBALANCE], 3)

    def test_the_warm_up_hold_and_the_old_empty_dictionary_agree(self):
        """数字不变：预热期没有仓位时，"不动"与"清仓"等价。"""
        from vlab import momentum

        dates = _dates(6)
        new = engine.backtest(
            momentum.make_weights_fn(lookback=3),
            _mat(6), dates, start_cash=1_000_000.0, rebal_dates=list(dates))
        old = engine.backtest(
            lambda d, m, ds, i: ({} if i < 3 else
                                {"sh510300": 0.3, "sh511010": 0.1}),
            _mat(6), dates, start_cash=1_000_000.0, rebal_dates=list(dates))
        self.assertEqual([c["eq"] for c in new["curve"]],
                         [c["eq"] for c in old["curve"]])


if __name__ == "__main__":
    unittest.main()
