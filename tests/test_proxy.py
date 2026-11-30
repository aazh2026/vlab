# -*- coding: utf-8 -*-
"""指数代理机制的回归测试（不依赖本地行情缓存，用合成数据）。

代理要接在 ETF 真实历史**之前**，一旦接缝处出现台阶，回测里就会凭空多出
（或少掉）一段收益。所以这里钉住三件事：

* 零漂移的代理可以被采纳，且接缝连续；
* 漂移过大的代理必须被拒绝，标的保持"上市前无价"（即真实的现金缺口）；
* 股息假设是显式声明的近似，且确实作用在代理序列上。
"""

import json
import math
import os
import random
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"),
)

from vlab import proxy  # noqa: E402
from vlab.core import risk_profile  # noqa: E402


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


def _grow_daily(dates, start_px, annual):
    """**按天**复利的价格序列。

    ``_years_between`` 只精确到月，所以按月复利的合成序列在同一个月里
    价格是平的 —— 那样"接缝那一步的涨跌"恒为 0，分不出预测与观测。
    """
    base = date(*[int(x) for x in dates[0].split("-")])
    out = []
    for d in dates:
        y, m, dd = [int(x) for x in d.split("-")]
        days = (date(y, m, dd) - base).days
        out.append((d, start_px * (1.0 + annual) ** (days / 365.0)))
    return out


class TestProxyAcceptance(unittest.TestCase):
    maxDiff = 2000

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-proxy-")
        self.dates = _dates("2010-01-04", 900)
        self.listed = self.dates[600]
        # 代理文件里放的是**价格指数**（不含股息）：模块会按声明的股息假设折成全收益
        self.raw_rows = _grow(self.dates, 1000.0, 0.03)
        _write(self.dir, "ixsh000300", self.raw_rows)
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
        self.assertLess(abs(c["drift_extrapolation"]), 0.01)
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

    def test_the_seam_has_two_different_numbers(self):
        """预测（漂移外推）与观测（接缝处真实跳变）必须分开表达。

        以前它们共用一个名字 ``seam_jump``，于是报告里那个数到底是
        预测还是观测，谁也说不清。现在分成两个字段。

        这里不止断言"两个键都在" —— 那样把两个字段合并成一个数，
        测试照样绿。这里按**各自的口径独立重算一遍**：预测是多步的
        外推，观测是接缝处那一步的实际涨跌。谁把它们合并，上面两条
        重算就会有一条对不上。
        """
        # 用**按天复利**的序列：接缝那一天才有真实的涨跌，观测值才不是 0
        # （按月复利的合成序列，同一个月里价格是平的，观测值恒为 0，
        #   那样就分不出"预测"和"观测"了）。
        daily = tempfile.mkdtemp(prefix="vlab-proxy-daily-")
        try:
            raw = _grow_daily(self.dates, 1000.0, 0.03)
            _write(daily, "ixsh000300", raw)
            adj = proxy._proxy_prices("ixsh000300", daily, {}, 0.03)
            etf_rows = [(d, p * 0.002) for d, p in adj if d >= self.listed]
            _write(daily, "sh510300", etf_rows)
            _px, info = proxy.prepare(daily, {})
        finally:
            shutil.rmtree(daily, ignore_errors=True)
        c = [x for x in info if x["code"] == "sh510300"][0]
        self.assertIn("drift_extrapolation", c)
        self.assertIn("measured_seam_jump", c)

        # ① 预测：把拟合出来的漂移外推到代理起点 —— 这是**多步**的量
        expected_pred = (1.0 + c["drift"]) ** c["seam_years"] - 1.0
        self.assertAlmostEqual(c["drift_extrapolation"], expected_pred, places=9)

        # ② 观测：拼接处**那一步**真的跳了多少 —— 代理最后一点 → ETF 第一点
        px = dict(adj)
        etf = dict(etf_rows)
        scale = etf[self.listed] / px[self.listed]
        left = max(d for d in px if d < self.listed)
        expected_obs = math.log(etf[self.listed] / (px[left] * scale))
        self.assertAlmostEqual(c["measured_seam_jump"], expected_obs, places=9)

        # 两个数**不是同一个量**：零漂移时预测 = 0，而观测是代理自己在
        # 接缝那一天的涨跌（不为零）。合并成一个数，上面②就会对不上。
        self.assertNotAlmostEqual(c["drift_extrapolation"],
                                  c["measured_seam_jump"], places=6)

    def test_a_divergent_proxy_shows_a_big_prediction_but_a_tiny_step(self):
        """预测说"接上去会偏 12%"，观测说"接缝那一步只跳了 0.02%"。

        这两个数不是一回事：前者是**预测**（把漂移外推回代理起点），
        后者是**观测**（拼接处真的跳了多少）。断言它们**不等**，
        这样以后谁想把它们合并成一个数，测试会先转红。
        """
        _write(self.dir, "ixsh000300", _grow(self.dates, 1000.0, 0.08))
        _px, info = proxy.prepare(self.dir, {})
        cand = [c for c in info if c["code"] == "sh510300"][0]
        self.assertGreater(abs(cand["drift_extrapolation"]), 0.05)
        self.assertLess(abs(cand["measured_seam_jump"]), 0.01)
        self.assertNotAlmostEqual(cand["drift_extrapolation"],
                                  cand["measured_seam_jump"], places=3)

    def test_the_tracking_error_is_reported(self):
        """漂移说的是"平均差多少"，跟踪误差说的是"围绕这个平均晃多大"。"""
        c = self._cand()
        self.assertIsNotNone(c["tracking_error_annual"])
        self.assertGreaterEqual(c["tracking_error_annual"], 0.0)

    def test_the_tracking_error_has_only_one_source(self):
        """跟踪误差只能有一个来源：日收益差的标准差年化。

        漂移拟合的残差是**水平差**（累积的对数比），拿它的标准差乘 √252
        年化，量纲就不对 —— 同一个名字会给出差四倍的两个数
        （实测：沪深300ETF 代理上是 31.6% 对 7.4%）。

        这里用一组**逐日不等价**的序列（ETF = 代理 × 比例 × 逐日噪声），
        让跟踪误差真的大于 0，断言候选上报的数就是风险侧那张表里的数。
        """
        daily = tempfile.mkdtemp(prefix="vlab-proxy-te-")
        try:
            raw = _grow_daily(self.dates, 1000.0, 0.03)
            _write(daily, "ixsh000300", raw)
            adj = proxy._proxy_prices("ixsh000300", daily, {}, 0.03)
            rng = random.Random(11)
            etf_rows = [(d, p * 0.002 * (1.0 + rng.gauss(0.0, 0.01)))
                        for d, p in adj if d >= self.listed]
            _write(daily, "sh510300", etf_rows)
            _px, info = proxy.prepare(daily, {})
        finally:
            shutil.rmtree(daily, ignore_errors=True)
        c = [x for x in info if x["code"] == "sh510300"][0]
        rp = c["risk_profile"]
        # 确实有差（不是退化数据）
        self.assertGreater(rp["tracking_error_annual"], 0.01)
        # 候选上的跟踪误差 == 风险侧那张表里的跟踪误差（同一个来源）
        self.assertAlmostEqual(c["tracking_error_annual"],
                               rp["tracking_error_annual"], places=12)
        # 水平残差是另一个东西，单独一个名字，不许混用
        self.assertIn("residual_deviation", c)
        self.assertIsNotNone(c["residual_deviation"])
        self.assertLess(c["residual_deviation"], 0.1)

    def test_the_candidate_carries_the_risk_profile(self):
        """风险侧对照表要挂在候选上（第二轮审查第 6 条要的 7 项）。"""
        c = self._cand()
        rp = c["risk_profile"]
        for key in ("tracking_error_annual", "return_correlation", "beta",
                    "downside_beta", "max_drawdown_difference",
                    "rolling_return_max_gap", "tail_correlation"):
            self.assertIn(key, rp)
        # 合成数据里 ETF 就是代理按比例缩放，两边完全同步
        self.assertAlmostEqual(rp["return_correlation"], 1.0, places=6)
        self.assertAlmostEqual(rp["beta"], 1.0, places=6)
        self.assertAlmostEqual(rp["max_drawdown_difference"], 0.0, places=6)

    def test_the_dirty_rows_are_reported_not_hidden(self):
        """代理链也过清洗管道：脏了多少行要查得到。"""
        rows = [(d, p) for d, p in self.raw_rows]
        rows.insert(3, ("2009-12-31", -1.0))   # 坏价
        _write(self.dir, "ixsh000300", rows)
        _px, info = proxy.prepare(self.dir, {})
        cand = [c for c in info if c["code"] == "sh510300"][0]
        self.assertGreaterEqual(cand["proxy_quality"]["quarantined"], 1)

    def test_a_bad_price_does_not_enter_the_proxy_series(self):
        """引擎会拒掉的坏价，不能从代理路径重新进回测。

        以前代理管道自己读原始缓存，这条缝是开着的。现在代理序列与
        漂移拟合都走 ``core.quality`` 那一份口径。
        """
        rows = [(d, p) for d, p in self.raw_rows]
        rows.insert(3, ("2009-12-31", -1.0))   # 坏价：负价格
        _write(self.dir, "ixsh000300", rows)
        px_series, info = proxy.prepare(self.dir, {})
        cand = [c for c in info if c["code"] == "sh510300"][0]
        # 坏价不能出现在代理序列里
        self.assertIn("sh510300", px_series)
        for d, p in px_series["sh510300"]:
            self.assertGreater(p, 0.0, d)
            self.assertNotEqual(d, "2009-12-31")
        # 坏价也不能把拟合带偏（漂移仍然是 0）
        self.assertLess(abs(cand["drift"]), 0.005)


class TestTrustedStart(unittest.TestCase):
    """接代理之前先对账：ETF 自己那段行情可信吗？

    红利 ETF 的前复权序列坏掉时，年度收益能和跟踪指数差出几百个百分点。
    这种数据不能进回测：可信起点定在最后一个对不上账的年份之后，
    被裁掉的缺口由同口径代理接上。
    """

    maxDiff = 2000

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-trust-")
        self.dates = _dates("2010-01-04", 900)
        _write(self.dir, "ixsh000300", _grow(self.dates, 1000.0, 0.03))
        self.adj = proxy._proxy_prices("ixsh000300", self.dir, {}, 0.03)
        adj_map = dict(self.adj)
        # 2010–2011：ETF 每年涨 40%，与指数差 30+pp —— 对不上账
        # 2012 起：ETF 就是指数（全收益口径）按比例缩放 —— 对得上
        self.rows = []
        for d in self.dates:
            if d < "2012-01-01":
                yrs = (date(*[int(x) for x in d.split("-")])
                       - date(2010, 1, 4)).days / 365.25
                self.rows.append((d, 1000.0 * 0.002 * (1.40 ** yrs)))
            else:
                self.rows.append((d, adj_map[d] * 0.002))
        _write(self.dir, "sh510300", self.rows)
        self.px_series, self.info = proxy.prepare(self.dir, {})

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _cand(self):
        for c in self.info:
            if c["code"] == "sh510300":
                return c
        return {}

    def test_unreconciled_years_are_detected(self):
        years = [y["year"] for y in self._cand()["unreconciled_years"]]
        self.assertIn("2010", years)
        self.assertIn("2011", years)
        self.assertNotIn("2012", years)

    def test_trusted_start_moves_past_the_bad_years(self):
        self.assertTrue(self._cand()["trusted_start"].startswith("2012"))
        self.assertGreater(self._cand()["trimmed_days"], 0)

    def test_trim_untrusted_cuts_the_bad_prefix(self):
        out = proxy.trim_untrusted({"sh510300": list(self.rows)}, self.info)
        self.assertEqual(out["sh510300"][0][0], self._cand()["trusted_start"])
        self.assertEqual(len(out["sh510300"]),
                         len([r for r in self.rows
                              if r[0] >= self._cand()["trusted_start"]]))

    def test_trimmed_etf_and_proxy_join_without_a_step(self):
        out = proxy.trim_untrusted({"sh510300": list(self.rows)}, self.info)
        out = proxy.stitch(out, self.px_series)
        rows = out["sh510300"]
        # 代理历史接在前面，接缝处价格连续
        idx = [i for i, r in enumerate(rows)
               if r[0] == self._cand()["trusted_start"]][0]
        ratio = rows[idx][1] / rows[idx - 1][1]
        self.assertGreater(ratio, 0.9)
        self.assertLess(ratio, 1.1)
        # 整段里没有一天涨跌超过 20%
        for i in range(1, len(rows)):
            self.assertLess(abs(rows[i][1] / rows[i - 1][1] - 1.0), 0.2)

    def test_a_clean_etf_is_not_trimmed(self):
        clean = [(d, p * 0.002) for d, p in self.adj]
        _write(self.dir, "sh510300", clean)
        _px, info = proxy.prepare(self.dir, {})
        cand = [c for c in info if c["code"] == "sh510300"][0]
        self.assertEqual(cand["trimmed_days"], 0)
        self.assertEqual(cand["unreconciled_years"], [])


class TestTheRiskProfile(unittest.TestCase):
    """代理质量的风险侧指标（第二轮审查第 6 条要的 7 项）。

    这里直接测 ``risk_profile.compare``：输入两条价格曲线，输出对照表。
    断言的是**方向**（像的时候该像、不像的时候该不像），不是具体数字 ——
    钉死数字只会让以后改口径时误伤。

    "算不出来"必须给 ``None``，不能给 0 —— 把"没有数据"说成"没问题"，
    是这套指标最容易犯的错。
    """

    def setUp(self):
        self.dates = _dates("2010-01-04", 400)
        rnd = random.Random(7)
        self.noise = [rnd.gauss(0.0, 0.01) for _ in self.dates]

    def _px(self, returns):
        out = {}
        p = 100.0
        for d, r in zip(self.dates, returns):
            p *= (1.0 + r)
            out[d] = p
        return out

    def test_two_identical_curves_look_identical(self):
        a = self._px(self.noise)
        r = risk_profile.compare(a, a)
        self.assertAlmostEqual(r["return_correlation"], 1.0, places=6)
        self.assertAlmostEqual(r["beta"], 1.0, places=6)
        self.assertAlmostEqual(r["tracking_error_annual"], 0.0, places=6)
        self.assertAlmostEqual(r["max_drawdown_difference"], 0.0, places=6)
        self.assertIsNotNone(r["downside_beta"])

    def test_a_curve_with_a_crash_shows_a_drawdown_difference(self):
        base = list(self.noise)
        crashed = list(base)
        for i in range(200, 240):
            crashed[i] -= 0.02
        r = risk_profile.compare(self._px(crashed), self._px(base))
        self.assertLess(r["max_drawdown_etf"], r["max_drawdown_proxy"])
        self.assertGreater(r["max_drawdown_difference"], 0.05)
        # 跟踪误差也要能看出来：偏离不是一条直线
        self.assertGreater(r["tracking_error_annual"], 0.0)

    def test_a_curve_with_the_same_shape_but_twice_the_swings_has_beta_two(self):
        doubled = [2.0 * x for x in self.noise]
        r = risk_profile.compare(self._px(doubled), self._px(self.noise))
        self.assertAlmostEqual(r["return_correlation"], 1.0, places=6)
        self.assertAlmostEqual(r["beta"], 2.0, places=6)
        self.assertGreater(r["tracking_error_annual"], 0.0)

    def test_the_tail_only_looks_at_the_worst_days(self):
        """整体相关高，不代表暴跌时一起跌。"""
        base = list(self.noise)
        etf = list(base)
        worst = sorted(range(len(base)), key=lambda i: base[i])[:20]
        for i in worst:
            etf[i] = -base[i]            # 基准最惨的时候，跟随方反而涨
        r = risk_profile.compare(self._px(etf), self._px(base))
        self.assertGreater(r["return_correlation"], 0.0)
        self.assertLess(r["tail_correlation"], r["return_correlation"])

    def test_a_short_phase_that_failed_shows_up_in_the_rolling_gap(self):
        base = list(self.noise)
        etf = list(base)
        for i in range(100, 200):
            etf[i] += 0.004             # 中间那段系统性地跑赢
        r = risk_profile.compare(self._px(etf), self._px(base))
        self.assertGreater(r["rolling_return_max_gap"], 0.0)
        self.assertGreaterEqual(r["rolling_return_mean_gap"], 0.0)

    def test_nothing_to_compare_gives_none_not_zero(self):
        r = risk_profile.compare({}, {})
        self.assertEqual(r["n_days"], 0)
        for key in ("return_correlation", "beta", "downside_beta",
                    "tracking_error_annual", "max_drawdown_etf",
                    "max_drawdown_difference", "rolling_return_max_gap",
                    "tail_correlation"):
            self.assertIsNone(r[key], key)


class TestTheInformationTimeAlignment(unittest.TestCase):
    """跨市场代理必须按**信息时点**配对。

    美股 D 日的收盘要到北京时间 D+1 凌晨才产生，而 QDII ETF 在 D+1 日
    15:00 收盘 —— 那一刻能拿到的最新美股收盘仍然是 D 日。

    按"同一天"配对，等于拿 ETF 当天收盘去比一个**还没发生**的美股收盘，
    相关性被系统性抹平（实测纳指 QDII 0.17、黄金 QDII 0.32；对齐之后
    分别是 0.63 与 0.66）。

    解法在数据准备层：跨市场代理的价格**回移一个交易会话**（日期标签
    不动）。漂移拟合、接缝缩放、风险侧指标因此都自动拿到"当时已知"的
    配对，不必各自再处理一次时点。
    """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-info-")
        self.dates = _dates("2013-01-02", 900)
        rnd = random.Random(23)
        px = 100.0
        self.raw = []
        for d in self.dates:
            px *= (1.0 + rnd.gauss(0.0, 0.012))
            self.raw.append((d, px))
        self.fx = {d: 1.0 for d, _ in self.raw}

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_a_cross_market_proxy_is_shifted_by_one_session(self):
        """回移按**代理自己的会话**往前挪，日期标签不动。"""
        _write(self.dir, "usQQQ.OQ", self.raw)
        got = proxy._proxy_prices("usQQQ.OQ", self.dir, self.fx, 0.0)
        # 只丢掉第一行（没有上一个会话可回移）
        self.assertEqual([d for d, _ in got], self.dates[1:])
        # 第 i 个标签装的是第 i-1 个会话的收盘
        for i, (_d, p) in enumerate(got):
            self.assertAlmostEqual(p, self.raw[i][1], places=8)

    def test_a_same_market_proxy_is_not_shifted(self):
        """A 股指数与 A 股 ETF 同一时段收盘 —— 同日配对本来就对，不许挪。"""
        _write(self.dir, "ixsh000300", self.raw)
        got = proxy._proxy_prices("ixsh000300", self.dir, self.fx, 0.0)
        self.assertEqual([d for d, _ in got], self.dates)
        self.assertAlmostEqual(got[0][1], self.raw[0][1], places=8)

    def test_the_etf_is_compared_with_what_it_knew(self):
        """合成一段 QDII：ETF 在第 i 天的价格 = 代理在上一个会话的收盘。

        回移对了 → 两条曲线完全重合（相关性 ≈ 1、漂移 = 0）；
        回移漏了 → 同日配对比的是错开一天的两段行情，相关性掉到 0 附近。
        """
        _write(self.dir, "usQQQ.OQ", self.raw)
        start = next(i for i, d in enumerate(self.dates)
                     if d.startswith("2014"))
        etf_rows = [(self.dates[i], self.raw[i - 1][1] * 0.5)
                    for i in range(start, len(self.dates))]
        _write(self.dir, "sh513100", etf_rows)
        _px_series, info = proxy.prepare(self.dir, self.fx)
        cand = [c for c in info if c["code"] == "sh513100"][0]
        self.assertEqual(cand["status"], "accepted", cand.get("reason"))
        rp = cand["risk_profile"]
        self.assertGreater(rp["return_correlation"], 0.95)
        self.assertLess(abs(cand["drift"]), 0.005)
        self.assertLess(rp["tracking_error_annual"], 0.01)

    def test_every_cross_market_proxy_declares_its_information_lag(self):
        """新增跨市场代理时，必须同时声明它的信息时滞。

        漏声明 = 默认 0 = 按同日配对 = 相关性被系统性抹平，而且没人会发现。
        """
        for _etf, (pcode, _dy, _note) in proxy.CANDIDATES.items():
            self.assertIn(pcode, proxy.PROXY_INFO_LAG, pcode)
            lag = proxy.PROXY_INFO_LAG[pcode]
            if pcode.startswith("us"):
                self.assertGreaterEqual(lag, 1, pcode)
            else:
                self.assertEqual(lag, 0, pcode)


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
