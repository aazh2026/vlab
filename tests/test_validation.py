# -*- coding: utf-8 -*-
"""引擎入口校验与数据体检（Phase 5a）。

第二轮外部审查带进来的第三件事：**引擎入口校验**。

回测的输入一旦坏了，错误不会停在入口：

* 零价 → 买入价被顶成 ``1e-12`` → 份额放大到 ``1e18`` 量级 → 净值炸到
  ``1.09e19``（实测）；
* NaN → 指标函数把坏点**悄悄丢掉** → 曲线少了一段 → CAGR 与最大回撤
  报出两个**不可能同时为真**的数。

这一组测试钉住两件事：

* **入口就抛**：坏数据进不了回测，抛出来的错要说清楚是哪个标的、哪一天；
* **体检能找到**：一条 ``vlab doctor`` 命令把缓存里的脏点一次找出来，
  并且**分得清"能被裁掉"与"裁不掉"**。

合成数据，不依赖本地行情缓存。
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"),
)

from vlab import cli, engine, metrics  # noqa: E402
from vlab.core import validation  # noqa: E402
from vlab.core.errors import ValidationError  # noqa: E402
from vlab.infrastructure.market_data.doctor import scan_cache  # noqa: E402


def _dates(n: int, start: str = "2024-01-01"):
    from datetime import date, timedelta
    first = date(*[int(x) for x in start.split("-")])
    return [(first + timedelta(days=i)).isoformat() for i in range(n)]


class TestTheEntryRefusesBadInput(unittest.TestCase):
    """引擎入口：坏数据进不来。"""

    def _mat(self, prices):
        return {
            "sh510300": list(prices),
            "sh510880": [10.0 + i for i in range(len(prices))],
        }

    def test_a_zero_price_is_refused_at_the_entry(self):
        mat = self._mat([10.0, 0.0, 11.0, 12.0])
        with self.assertRaises(ValidationError) as ctx:
            engine.backtest(engine.const_weights({"sh510300": 1.0}), mat,
                            _dates(4), start_cash=1_000_000.0)
        self.assertIn("sh510300", str(ctx.exception))

    def test_a_zero_price_can_no_longer_explode_the_equity(self):
        """零价在第一天 → 份额被顶到 1e18 → 净值炸到 1e19。入口必须挡住。"""
        mat = self._mat([0.0, 10.0, 11.0, 12.0])
        with self.assertRaises(ValidationError):
            engine.backtest(engine.const_weights({"sh510300": 1.0}), mat,
                            _dates(4), start_cash=1_000_000.0)

    def test_a_nan_price_is_refused_at_the_entry(self):
        mat = self._mat([10.0, float("nan"), 11.0, 12.0])
        with self.assertRaises(ValidationError) as ctx:
            engine.backtest(engine.const_weights({"sh510300": 1.0}), mat,
                            _dates(4), start_cash=1_000_000.0)
        self.assertIn("not_a_number", str(ctx.exception))

    def test_a_negative_price_is_refused_at_the_entry(self):
        mat = self._mat([10.0, -3.0, 11.0, 12.0])
        with self.assertRaises(ValidationError) as ctx:
            engine.backtest(engine.const_weights({"sh510300": 1.0}), mat,
                            _dates(4), start_cash=1_000_000.0)
        self.assertIn("non_positive", str(ctx.exception))

    def test_a_missing_quote_is_fine(self):
        """那天没有报价（None）是合法的 —— 上市前、停牌都长这样。"""
        mat = self._mat([10.0, None, 11.0, 12.0])
        result = engine.backtest(engine.const_weights({"sh510300": 1.0}), mat,
                                 _dates(4), start_cash=1_000_000.0)
        self.assertEqual(len(result["curve"]), 4)

    def test_the_error_says_which_asset_and_which_day(self):
        mat = self._mat([10.0, 0.0, 11.0, 12.0])
        with self.assertRaises(ValidationError) as ctx:
            engine.backtest(engine.const_weights({"sh510300": 1.0}), mat,
                            _dates(4), start_cash=1_000_000.0)
        message = str(ctx.exception)
        self.assertIn("sh510300", message)
        self.assertIn("2024-01-02", message)

    def test_the_length_must_match_the_dates(self):
        mat = {"sh510300": [10.0, 11.0, 12.0]}
        with self.assertRaises(ValidationError) as ctx:
            engine.backtest(engine.const_weights({"sh510300": 1.0}), mat,
                            _dates(4), start_cash=1_000_000.0)
        self.assertIn("length_mismatch", str(ctx.exception))


class TestTheMetricsRefuseBadNumbers(unittest.TestCase):
    """指标层：NaN 不许被悄悄丢掉。"""

    def test_a_nan_equity_is_refused(self):
        with self.assertRaises(ValidationError):
            metrics.cagr([1_000_000.0, float("nan"), 1_100_000.0])

    def test_an_infinite_equity_is_refused(self):
        with self.assertRaises(ValidationError):
            metrics.cagr([1_000_000.0, float("inf"), 1_100_000.0])

    def test_a_zero_in_the_equity_is_kept_not_dropped(self):
        """0 的意思是"归零了"，丢掉它等于假装那一段不存在。

        丢掉 → CAGR 报 0（像"从没亏过"）；保留 → CAGR 报 -100%。
        """
        self.assertAlmostEqual(metrics.cagr([1_000_000.0, 0.0, 0.0]), -1.0)

    def test_the_two_numbers_cannot_both_be_true(self):
        """NaN 被丢掉后，CAGR 与最大回撤会报出不可能同时为真的组合。"""
        curve = [1_000_000.0, 1_000_000.0, float("nan"), 1_200_000.0]
        with self.assertRaises(ValidationError):
            metrics.cagr(curve)
        with self.assertRaises(ValidationError):
            metrics.max_drawdown(curve)


class TestTheChecksFindTheProblem(unittest.TestCase):
    """体检用的那套判定本身也要对。"""

    def test_a_duplicate_date_is_found(self):
        issues = validation.check_series({"sh510300": [("2024-01-01", 1.0),
                                                       ("2024-01-01", 2.0)]})
        kinds = [issue.kind for issue in issues]
        self.assertIn(validation.KIND_DUPLICATE_DATE, kinds)

    def test_the_dates_must_not_go_backwards(self):
        issues = validation.check_series({"sh510300": [("2024-01-02", 1.0),
                                                       ("2024-01-01", 2.0)]})
        kinds = [issue.kind for issue in issues]
        self.assertIn(validation.KIND_OUT_OF_ORDER, kinds)

    def test_a_bad_date_is_found(self):
        issues = validation.check_series({"sh510300": [("2024-13-45", 1.0)]})
        kinds = [issue.kind for issue in issues]
        self.assertIn(validation.KIND_BAD_DATE, kinds)

    def test_two_spellings_of_the_same_day_are_a_duplicate(self):
        """比对的是解析出来的日期，不是字符串 —— "2024/01/01" 与
        "2024-01-01" 是同一天。"""
        issues = validation.check_series({"sh510300": [("2024-01-01", 1.0),
                                                       ("2024/01/01", 2.0)]})
        kinds = [issue.kind for issue in issues]
        self.assertIn(validation.KIND_DUPLICATE_DATE, kinds)

    def test_a_clean_series_has_no_issue(self):
        issues = validation.check_series({"sh510300": [("2024-01-01", 1.0),
                                                       ("2024-01-02", 2.0)]})
        self.assertEqual(issues, [])

    def test_the_row_checks_find_a_dirty_price(self):
        issues = validation.check_rows([{"d": "2024-01-01", "c": 1.0},
                                        {"d": "2024-01-02", "c": -2.0}], "sh510300")
        kinds = [issue.kind for issue in issues]
        self.assertIn(validation.KIND_NON_POSITIVE, kinds)

    def test_the_row_checks_find_an_impossible_move(self):
        issues = validation.check_rows([{"d": "2024-01-01", "c": 1.0},
                                        {"d": "2024-01-02", "c": 5.0}], "sh510300")
        kinds = [issue.kind for issue in issues]
        self.assertIn(validation.KIND_IMPOSSIBLE_MOVE, kinds)

    def test_the_cut_off_ones_are_the_handled_ones(self):
        """能裁掉的与裁不掉的，必须分得清。"""
        self.assertIn(validation.KIND_NON_POSITIVE, validation.HANDLED_KINDS)
        self.assertIn(validation.KIND_IMPOSSIBLE_MOVE, validation.HANDLED_KINDS)
        self.assertIn(validation.KIND_DUPLICATE_DATE, validation.BLOCKING_KINDS)
        self.assertIn(validation.KIND_OUT_OF_ORDER, validation.BLOCKING_KINDS)


class TestTheDoctorLooksAtTheCache(unittest.TestCase):
    """``vlab doctor``：把缓存里的脏点一次找出来。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-doctor-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _write(self, name, rows):
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as handle:
            json.dump(rows, handle)

    def test_a_clean_cache_passes(self):
        self._write("sh510300.json", [{"d": "2024-01-01", "c": 1.0},
                                       {"d": "2024-01-02", "c": 1.1}])
        report = scan_cache(self.dir)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["n_issues"], 0)

    def test_the_doctor_finds_the_dirty_rows(self):
        self._write("sh510880.json", [{"d": "2024-01-01", "c": 1.0},
                                       {"d": "2024-01-02", "c": 5.0}])
        report = scan_cache(self.dir)
        self.assertEqual(report["status"], "warn")
        self.assertEqual(report["n_blocking"], 0)
        kinds = [issue["kind"] for issue in report["files"][0]["issues"]]
        self.assertIn(validation.KIND_IMPOSSIBLE_MOVE, kinds)

    def test_the_doctor_says_how_many_days_the_engine_will_cut(self):
        self._write("sh510880.json", [{"d": "2024-01-01", "c": 1.0},
                                       {"d": "2024-01-02", "c": 5.0},
                                       {"d": "2024-01-03", "c": 5.1}])
        report = scan_cache(self.dir)
        item = report["files"][0]
        self.assertEqual(item["n_dropped"], 2)
        self.assertEqual(item["n_usable"], 1)
        self.assertEqual(item["dropped_from"], "2024-01-03")

    def test_the_doctor_refuses_the_unfixable(self):
        """日期重复裁不掉 —— 它必须被报成"挡住回测"的那一类。"""
        self._write("sh510300.json", [{"d": "2024-01-01", "c": 1.0},
                                       {"d": "2024-01-01", "c": 1.1}])
        report = scan_cache(self.dir)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["n_blocking"], 1)

    def test_a_file_that_is_not_a_quote_list_is_skipped(self):
        with open(os.path.join(self.dir, "fx_usdcny_meta.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"source": "ecb"}, handle)
        report = scan_cache(self.dir)
        self.assertEqual(report["n_files"], 0)
        self.assertIn("fx_usdcny_meta.json", report["skipped"])

    def test_the_doctor_and_the_entry_use_the_same_rules(self):
        """体检说"这里坏了"，入口就必须真的会拒 —— 一套判定，两处用。"""
        rows = [{"d": "2024-01-01", "c": 1.0}, {"d": "2024-01-01", "c": 1.1}]
        self._write("sh510300.json", rows)
        report = scan_cache(self.dir)
        self.assertEqual(report["n_blocking"], 1)
        with self.assertRaises(ValidationError):
            validation.validate_rows(rows, "sh510300")

    def _run_doctor(self):
        """跑一次 ``vlab doctor``（输出静音），返回退出码。"""
        import contextlib
        import io

        original = cli.DATA_DIR
        cli.DATA_DIR = self.dir
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer):
                code = cli.main(["doctor"])
        finally:
            cli.DATA_DIR = original
        return code, buffer.getvalue()

    def test_the_command_runs_and_says_so(self):
        self._write("sh510300.json", [{"d": "2024-01-01", "c": 1.0}])
        code, output = self._run_doctor()
        self.assertEqual(code, 0)
        self.assertIn("sh510300", output)

    def test_the_command_fails_on_the_unfixable(self):
        self._write("sh510300.json", [{"d": "2024-01-01", "c": 1.0},
                                       {"d": "2024-01-01", "c": 1.1}])
        code, _output = self._run_doctor()
        self.assertEqual(code, 1)


class TestTheRealCacheIsClean(unittest.TestCase):
    """真数据：体检要能跑通，而且说出来的结论要跟引擎一致。"""

    def test_the_real_cache_has_no_blocking_issue(self):
        from vlab.engine import default_data_dir
        data_dir = default_data_dir()
        if not os.path.isdir(data_dir):
            self.skipTest("本地没有行情缓存")
        report = scan_cache(data_dir)
        self.assertEqual(report["n_blocking"], 0,
                         msg="缓存里有裁不掉的问题：{0}".format(
                             [f for f in report["files"] if f["n_blocking"]]))


if __name__ == "__main__":
    unittest.main()
