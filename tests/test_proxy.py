# -*- coding: utf-8 -*-
"""指数代理机制的回归测试（不依赖本地行情缓存，用合成数据）。

代理要接在 ETF 真实历史**之前**，一旦接缝处出现台阶，回测里就会凭空多出
（或少掉）一段收益。所以这里钉住三件事：

* 零漂移的代理可以被采纳，且接缝连续；
* 漂移过大的代理必须被拒绝，标的保持"上市前无价"（即真实的现金缺口）；
* 股息假设是显式声明的近似，且确实作用在代理序列上。
"""

import json
import os
import shutil
import tempfile
import unittest
from datetime import date, timedelta

from vlab import proxy


def _dates(start: str, n: int):
    d0 = date(*[int(x) for x in start.split("-")])
    out = []
    d = d0
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _grow(dates, start_px, annual):
    """按年化增速生成价格序列（复利，按自然日折算）。"""
    from vlab.engine import _years_between
    base = dates[0]
    return [(d, start_px * (1.0 + annual) ** _years_between(base, d)) for d in dates]


class TestProxyAcceptance(unittest.TestCase):
    maxDiff = 2000

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-proxy-")
        self.dates = _dates("2010-01-04", 900)
        self.listed = self.dates[600]
        # 代理文件里放的是**价格指数**（不含股息）：模块会按声明的股息假设折成全收益
        _write(self.dir, "ixsh000300", _grow(self.dates, 1000.0, 0.03))
        # 折成全收益之后的形态，ETF 就是它按固定比例缩放（于是相对漂移恰好为 0）
        self.adj_rows = proxy._proxy_prices("ixsh000300", self.dir, {}, 0.03)
        # ETF：同一序列按固定比例缩放（零漂移），但只从"上市日"起才有价
        self.etf_rows = [(d, p * 0.002) for d, p in self.adj_rows if d >= self.listed]
        _write(self.dir, "sh510300", self.etf_rows)
        self.px_series, self.info = proxy.prepare(self.dir, {})

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cand(self, code="sh510300"):
        for c in self.info:
            if c["code"] == code:
                return c
        return {}

    def test_zero_drift_proxy_is_accepted(self):
        head = [(d, p * 0.002) for d, p in self.adj_rows if d < self.listed]
        self.assertEqual(self.px_series.get("sh510300"), head)
        self.assertEqual(self._cand()["status"], "accepted")

    def test_accepted_proxy_has_a_continuous_seam(self):
        c = self._cand()
        self.assertLess(abs(c["seam_jump"]), 0.01)
        self.assertLess(abs(c["drift"]), 0.005)
        # 接缝处：代理最后一点与 ETF 第一点的比值，应与其它日期一致
        px = dict(self.adj_rows)
        etf = dict(self.etf_rows)
        seam_ratio = etf[self.listed] / px[self.listed]
        other = etf[self.dates[700]] / px[self.dates[700]]
        self.assertAlmostEqual(seam_ratio / other, 1.0, places=6)

    def test_divergent_proxy_is_rejected(self):
        # 代理比 ETF 每年多涨 5% —— 接缝会造出假台阶，必须拒绝
        _write(self.dir, "ixsh000300", _grow(self.dates, 1000.0, 0.08))
        px_series, info = proxy.prepare(self.dir, {})
        self.assertNotIn("sh510300", px_series)
        cand = [c for c in info if c["code"] == "sh510300"][0]
        self.assertEqual(cand["status"], "rejected")
        self.assertIn("漂移", cand["reason"])

    def test_rejected_mapping_leaves_the_listing_date_untouched(self):
        _write(self.dir, "ixsh000300", _grow(self.dates, 1000.0, 0.08))
        px_series, _info = proxy.prepare(self.dir, {})
        self.assertEqual(px_series, {})
        series = {"sh510300": list(self.etf_rows)}
        out = proxy.stitch(series, px_series)
        self.assertEqual(out["sh510300"][0][0], self.listed)

    def test_stitch_prepends_and_keeps_the_etf_prices(self):
        series = {"sh510300": list(self.etf_rows)}
        out = proxy.stitch(series, self.px_series)
        self.assertLess(out["sh510300"][0][0], self.listed)
        # ETF 自己那段价格不能被改动
        self.assertEqual(out["sh510300"][-1:], series["sh510300"][-1:])

    def test_dividend_assumption_compounds_the_proxy(self):
        from vlab.engine import _years_between
        rows = _grow(_dates("2020-01-02", 400), 100.0, 0.0)
        _write(self.dir, "ixsh000300", rows)
        plain = proxy._proxy_prices("ixsh000300", self.dir, {}, 0.0)
        with_div = proxy._proxy_prices("ixsh000300", self.dir, {}, 0.05)
        years = _years_between(rows[0][0], rows[-1][0])
        self.assertAlmostEqual(with_div[-1][1] / plain[-1][1], 1.05 ** years, places=6)

    def test_missing_proxy_data_is_reported_not_silently_skipped(self):
        _px, info = proxy.prepare(self.dir, {})
        cand = [c for c in info if c["code"] == "sh513100"][0]
        self.assertEqual(cand["status"], "rejected")
        self.assertIn("缺少", cand["reason"])


class TestProxyFacts(unittest.TestCase):
    def test_facts_include_thresholds_and_no_proxy_gaps(self):
        f = proxy.facts(tempfile.gettempdir(), {})
        self.assertIn("thresholds", f)
        self.assertIn("no_proxy", f)
        self.assertTrue(any(x["code"] == "sh511010" for x in f["no_proxy"]))


def _write(dirpath, code, rows):
    key = code.replace(":", "_").replace(".", "_")
    with open(os.path.join(dirpath, key + ".json"), "w") as fh:
        json.dump([{"d": d, "c": c} for d, c in rows], fh)


if __name__ == "__main__":
    unittest.main()
