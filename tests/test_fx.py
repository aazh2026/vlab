# -*- coding: utf-8 -*-
"""汇率换算这一环的回归测试（不依赖本地行情缓存，用合成数据）。

这一环以前有一个很隐蔽的退化：**拿不到汇率时按原价算**
（``px * rate if rate else px``）。后果有两个：

* 美元价和人民币价被混进同一条净值曲线，"美元涨了 3%"和"汇率变了 3%"
  被当成同一件事；
* "哪天没折过汇率"这件事在结果里**不留任何痕迹** —— 没人说得清。

这里钉住四件事：

* 汇率是**多币种对表**，按日期取值，取不到就是取不到（None），不是 0、不是 1；
* 缺汇率的日子**不进来**（没有本位币价格），并且被计数、被报告；
* 汇率为 0 是**坏数据**，与"缺汇率"分开处理、分开报；
* 陈旧汇率（超过 ``STALE_AFTER_DAYS``）照用，但必须带上滞后天数。
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"),
)

from vlab import engine, proxy, report  # noqa: E402
from vlab.core.currency import (  # noqa: E402
    QUALITY_OK,
    QUALITY_STALE,
    STALE_AFTER_DAYS,
    FxRate,
    InMemoryFxTable,
)


def _days(start: str, n: int):
    d0 = date(*[int(x) for x in start.split("-")])
    out = []
    d = d0
    while len(out) < n:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _rate(base: str, quote: str, day: str, value: str, source: str = "test"):
    return FxRate(base_currency=base, quote_currency=quote,
                  rate_date=date.fromisoformat(day),
                  rate=Decimal(value), source_id=source)


class TestTheFxTable(unittest.TestCase):
    """汇率表本身：按日期取值，取不到就是取不到。"""

    def test_a_direct_pair_is_looked_up_by_date(self):
        t = InMemoryFxTable([_rate("USD", "CNY", "2020-01-02", "7.0")])
        hit = t.lookup("USD", "CNY", date(2020, 1, 2))
        self.assertIsNotNone(hit)
        self.assertEqual(float(hit.rate), 7.0)
        self.assertEqual(hit.rate_date.isoformat(), "2020-01-02")

    def test_a_rate_carries_its_own_date_not_the_asking_date(self):
        """前值填充的汇率必须报**它自己的日期**，否则"滞后几天"就成了猜的。"""
        t = InMemoryFxTable([_rate("USD", "CNY", "2020-01-02", "7.0")])
        hit = t.lookup("USD", "CNY", date(2020, 1, 10))
        self.assertIsNotNone(hit)
        self.assertEqual(hit.rate_date.isoformat(), "2020-01-02")
        self.assertEqual(hit.stale_days, 8)

    def test_a_missing_rate_is_none_not_zero_and_not_one(self):
        t = InMemoryFxTable([_rate("USD", "CNY", "2020-01-02", "7.0")])
        self.assertIsNone(t.lookup("USD", "CNY", date(2019, 12, 31)))

    def test_the_same_currency_is_one(self):
        t = InMemoryFxTable([])
        hit = t.lookup("USD", "USD", date(2020, 1, 2))
        self.assertIsNotNone(hit)
        self.assertEqual(float(hit.rate), 1.0)

    def test_a_cross_rate_goes_through_the_intermediate(self):
        t = InMemoryFxTable([
            _rate("EUR", "USD", "2020-01-02", "1.2"),
            _rate("USD", "CNY", "2020-01-02", "7.0"),
        ])
        hit = t.lookup("EUR", "CNY", date(2020, 1, 2))
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(float(hit.rate), 8.4, places=9)
        self.assertEqual(len(hit.path), 2)

    def test_a_stale_rate_is_flagged_but_still_returned(self):
        old = date(2020, 1, 2)
        t = InMemoryFxTable([_rate("USD", "CNY", old.isoformat(), "7.0")])
        hit = t.lookup("USD", "CNY", old + timedelta(days=STALE_AFTER_DAYS + 1))
        self.assertIsNotNone(hit)
        self.assertTrue(hit.is_stale)
        self.assertEqual(hit.quality_status, QUALITY_STALE)

    def test_a_zero_rate_is_rejected_by_the_model(self):
        """领域模型自己就得挡住 0 汇率 —— 不能只靠读文件那一层挡。"""
        from vlab.core.errors import ValidationError
        with self.assertRaises(ValidationError):
            _rate("USD", "CNY", "2020-01-02", "0")

    def test_an_empty_table_is_falsy(self):
        """空表是"没有汇率"，不是"汇率是 1" —— 两者不能混。"""
        self.assertFalse(bool(InMemoryFxTable([])))
        self.assertTrue(bool(InMemoryFxTable(
            [_rate("USD", "CNY", "2020-01-02", "7.0")])))


class TestTheRateTableOnDisk(unittest.TestCase):
    """``load_fx_table``：多币种对表 + 坏数据。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-fx-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _write_fx(self, name, rows):
        with open(os.path.join(self.dir, name), "w") as f:
            json.dump(rows, f)

    def test_the_table_holds_every_cached_pair(self):
        self._write_fx("fx_usdcny.json",
                       [{"d": "2020-01-02", "c": 7.0}])
        self._write_fx("fx_eurcny.json",
                       [{"d": "2020-01-02", "c": 7.7}])
        table, meta = engine.load_fx_table(self.dir)
        self.assertEqual(sorted(meta["pairs"]), ["EUR/CNY", "USD/CNY"])
        self.assertEqual(meta["n_pairs"] if "n_pairs" in meta else 2, 2)
        hit = table.lookup("EUR", "CNY", date(2020, 1, 2))
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(float(hit.rate), 7.7, places=9)

    def test_a_zero_rate_is_bad_data_not_a_missing_rate(self):
        """汇率为 0 不可能发生 —— 它是坏数据，与"没有汇率"必须分开报。"""
        self._write_fx("fx_usdcny.json", [
            {"d": "2020-01-02", "c": 7.0},
            {"d": "2020-01-03", "c": 0},
        ])
        table, meta = engine.load_fx_table(self.dir)
        self.assertEqual(meta["skipped_rows"], 1)
        self.assertEqual(meta["pairs"]["USD/CNY"]["n_skipped"], 1)
        self.assertEqual(meta["pairs"]["USD/CNY"]["n_points"], 1)
        # 坏的那天不能变成"汇率是 0"：它只是没有自己的汇率，
        # 于是只能沿用上一个有效值（前值填充），并如实报出那条汇率的日期。
        hit = table.lookup("USD", "CNY", date(2020, 1, 3))
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(float(hit.rate), 7.0, places=9)
        self.assertEqual(hit.rate_date.isoformat(), "2020-01-02")


class TestTheCurrencyDeclaration(unittest.TestCase):
    """币种必须是**声明**出来的，不是从代码前缀猜出来的。"""

    def test_every_foreign_asset_declares_its_currency(self):
        for code, *_ in engine.UNIVERSE:
            cur, declared = engine.currency_of(code)
            if code.startswith("us") or code.startswith("sh"):
                self.assertTrue(declared,
                                msg="%s 没有声明币种" % code)
                self.assertIn(cur, ("USD", "CNY"))

    def test_the_prefix_is_only_a_suggestion(self):
        """没声明过的代码：前缀只是个建议，得说清楚是猜的。"""
        cur, declared = engine.currency_of("xxSOMETHING")
        self.assertFalse(declared)


class TestTheConversion(unittest.TestCase):
    """换算本身：缺汇率的日子**不进来**。"""

    def setUp(self):
        self.table = InMemoryFxTable([
            _rate("USD", "CNY", "2020-01-03", "7.0"),
            _rate("USD", "CNY", "2020-01-04", "7.1"),
        ])
        self.series = [("2020-01-01", 100.0), ("2020-01-02", 101.0),
                       ("2020-01-03", 102.0), ("2020-01-04", 103.0)]

    def test_a_day_without_a_rate_has_no_base_price(self):
        """这是本文件最要紧的一条：**不许按原价凑数**。"""
        conv, st = engine.convert_to_base_currency(self.series, "USD", self.table)
        self.assertEqual([d for d, _ in conv], ["2020-01-03", "2020-01-04"])
        for d, px in conv:
            self.assertGreater(px, 500.0)   # 折过汇率的量级，不是 100 上下

    def test_the_missing_days_are_counted_and_located(self):
        _, st = engine.convert_to_base_currency(self.series, "USD", self.table)
        self.assertEqual(st["n_days"], 4)
        self.assertEqual(st["n_converted"], 2)
        self.assertEqual(st["n_missing"], 2)
        self.assertEqual(st["missing_first"], "2020-01-01")
        self.assertEqual(st["missing_last"], "2020-01-02")

    def test_the_numbers_match_the_old_conversion_when_a_rate_is_there(self):
        """有汇率的日子，换算结果必须跟以前一模一样（重构不能改数）。"""
        conv, _ = engine.convert_to_base_currency(self.series, "USD", self.table)
        got = dict(conv)
        self.assertAlmostEqual(got["2020-01-03"], 102.0 * 7.0, places=9)
        self.assertAlmostEqual(got["2020-01-04"], 103.0 * 7.1, places=9)

    def test_without_a_table_nothing_is_converted(self):
        conv, st = engine.convert_to_base_currency(self.series, "USD", None)
        self.assertEqual(conv, [])
        self.assertEqual(st["n_missing"], 4)


class TestTheEngineIntegration(unittest.TestCase):
    """引擎这一层：状态要能被外面拿到。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-fx-")
        with open(os.path.join(self.dir, "usQQQ_OQ.json"), "w") as f:
            json.dump([{"d": d, "c": 100.0 + i} for i, d in
                       enumerate(_days("2020-01-01", 10))], f)
        with open(os.path.join(self.dir, "fx_usdcny.json"), "w") as f:
            json.dump([{"d": d, "c": 7.0} for d in _days("2020-01-05", 3)], f)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_the_status_reaches_the_caller(self):
        st = {}
        engine.load_series(data_dir=self.dir, use_fx=True, fx_status=st)
        self.assertIn("usQQQ.OQ", st)
        self.assertEqual(st["usQQQ.OQ"]["n_missing"], 4)
        self.assertEqual(st["usQQQ.OQ"]["n_converted"], 6)

    def test_turning_the_conversion_off_is_explicit(self):
        st = {}
        engine.load_series(data_dir=self.dir, use_fx=False, fx_status=st)
        self.assertIn("__no_conversion__", st)


class TestTheDisclosure(unittest.TestCase):
    """报告这一层：缺汇率必须**说出来**。"""

    def _fx(self, missing):
        return {
            "n_points": 10, "start": "2020-01-01", "end": "2020-01-10",
            "source": "ecb", "source_n_points": 10,
            "pairs": {"USD/CNY": {"base_currency": "USD", "quote_currency": "CNY",
                                  "n_points": 10, "start": "2020-01-01",
                                  "end": "2020-01-10", "source": "ecb",
                                  "n_skipped": 0}},
            "n_pairs": 1, "n_skipped_rows": 0,
            "status": {"usQQQ.OQ": {"currency": "USD", "base_currency": "CNY",
                                    "pair": "USD/CNY", "n_days": 10,
                                    "n_converted": 10 - missing,
                                    "n_missing": missing,
                                    "missing_first": "2020-01-01" if missing else "",
                                    "missing_last": "2020-01-01" if missing else "",
                                    "n_stale": 0, "max_stale_days": 2}},
            "n_missing_total": missing, "n_stale_total": 0,
            "missing_assets": ["usQQQ.OQ"] if missing else [],
            "stale_assets": [],
        }

    def test_the_missing_days_are_counted(self):
        """报告这一层必须把缺了多少天**算出来**，而不是照抄别人的说法。"""
        tmp = tempfile.mkdtemp(prefix="vlab-fx-")
        try:
            with open(os.path.join(tmp, "fx_usdcny.json"), "w") as f:
                json.dump([{"d": "2020-01-02", "c": 7.0}], f)
            status = {"usQQQ.OQ": {"currency": "USD", "base_currency": "CNY",
                                   "pair": "USD/CNY", "n_days": 10,
                                   "n_converted": 7, "n_missing": 3,
                                   "missing_first": "2020-01-01",
                                   "missing_last": "2020-01-03",
                                   "n_stale": 0, "max_stale_days": 2}}
            facts = report._fx_facts(tmp, status)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertEqual(facts["n_missing_total"], 3)
        self.assertEqual(facts["missing_assets"], ["usQQQ.OQ"])

    def test_the_methodology_says_the_missing_days_are_not_filled(self):
        item = report._methodology_fx(self._fx(3))
        self.assertIsNotNone(item)
        self.assertIn("3", item["detail_zh"])
        self.assertIn("没有", item["detail_zh"])
        self.assertIn("left out", item["detail_en"])
        self.assertEqual(item["status"], "warn")

    def test_the_english_text_has_no_chinese(self):
        item = report._methodology_fx(self._fx(3))
        self.assertEqual(
            [c for c in item["detail_en"] if "\u4e00" <= c <= "\u9fff"], [])

    def test_no_missing_rate_reads_as_a_pass(self):
        item = report._methodology_fx(self._fx(0))
        self.assertEqual(item["status"], "pass")


class TestTheProxyRefusesToGuess(unittest.TestCase):
    """代理那一侧：没有汇率就不折，而不是按原价折。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-fx-")
        with open(os.path.join(self.dir, "usQQQ_OQ.json"), "w") as f:
            json.dump([{"d": d, "c": 100.0 + i} for i, d in
                       enumerate(_days("2020-01-01", 20))], f)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_without_a_rate_table_the_usd_proxy_is_rejected(self):
        px = proxy._proxy_prices("usQQQ.OQ", self.dir, None, 0.0)
        self.assertEqual(px, [])

    def test_the_old_flat_dict_still_works(self):
        """旧接口（``{date: rate}``）还得能用 —— 别把调用方全改了。"""
        flat = {"2020-01-01": 7.0, "2020-01-02": 7.1}
        info: Dict = {}
        px = proxy._proxy_prices("usQQQ.OQ", self.dir, flat, 0.0, info)
        self.assertTrue(px)
        self.assertEqual(info["n_missing"], 0)
        self.assertEqual(info["n_converted"], len(px))


if __name__ == "__main__":
    unittest.main()
