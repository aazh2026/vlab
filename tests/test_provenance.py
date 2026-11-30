# -*- coding: utf-8 -*-
"""行级来源标记与三种实验语义（Phase 4d）。

第二轮外部审查第 1 条：把**事后校准**的指数代理接到 ETF 上市之前，
那段历史就不是"当时能拿到的信息"了 —— 可以用来做研究重建，但不能
继续叫"无前视偏差回测"。

这一组测试钉住两件事：

* **每一行行情都说得出是从哪儿来的**：真实行情 / 模型合成 / 代理拼接；
* **三种实验语义是分开声明的**，不是一根 ``use_proxy`` 开关；
  换语义之后，"长窗口里有多少来自后见之明"必须能被量出来。

合成数据，不依赖本地行情缓存。
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"),
)

from vlab import engine, proxy, semantics  # noqa: E402
from vlab.core import provenance  # noqa: E402
from vlab.core.errors import ValidationError  # noqa: E402
from vlab.infrastructure.database.connection import Database  # noqa: E402
from vlab.infrastructure.market_data import QuoteLanding  # noqa: E402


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
    from vlab.engine import _years_between
    base = dates[0]
    return [(d, start_px * (1.0 + annual) ** _years_between(base, d)) for d in dates]


def _write(dirpath, code, rows):
    key = code.replace(":", "_").replace(".", "_")
    with open(os.path.join(dirpath, key + ".json"), "w") as fh:
        json.dump([{"d": d, "c": c} for d, c in rows], fh)


def _row(day, close):
    return {"d": day, "o": float(close), "c": float(close),
            "h": float(close), "l": float(close), "v": 1.0}


class TestTheSemanticsAreDeclared(unittest.TestCase):
    """三种语义是**声明**，不是开关的别名。"""

    def test_the_three_semantics_are_declared(self):
        self.assertEqual(
            sorted(semantics.SEMANTICS.keys()),
            ["investable", "point_in_time", "reconstructed"],
        )

    def test_an_unknown_semantics_name_is_refused(self):
        """名字不认识就报错 —— 静默退回默认等于偷偷改了口径。"""
        with self.assertRaises(ValueError):
            semantics.semantics_of("no_such_semantics")

    def test_only_the_reconstructed_semantics_allows_a_proxy(self):
        for key, sem in semantics.SEMANTICS.items():
            if key == "reconstructed":
                self.assertTrue(sem.allow_proxy, key)
            else:
                self.assertFalse(sem.allow_proxy, key)

    def test_the_default_semantics_is_reconstructed(self):
        """默认口径不变 —— 今天的数字不许因为换开关而动。"""
        self.assertEqual(semantics.DEFAULT_SEMANTICS, "reconstructed")
        self.assertEqual(
            semantics.semantics_of(semantics.DEFAULT_SEMANTICS).allow_proxy, True)

    def test_every_semantics_says_what_it_means_in_both_languages(self):
        for key, sem in semantics.SEMANTICS.items():
            self.assertTrue(sem.label_zh, key)
            self.assertTrue(sem.label_en, key)
            self.assertTrue(sem.note_zh, key)
            self.assertTrue(sem.note_en, key)


class TestTheLineageOfEveryRow(unittest.TestCase):
    """每一行行情都说得出是从哪儿来的。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-prov-")
        self.dates = _dates("2010-01-04", 900)
        self.listed = self.dates[600]
        raw = _grow(self.dates, 1000.0, 0.03)
        _write(self.dir, "ixsh000300", raw)
        adj = proxy._proxy_prices("ixsh000300", self.dir, {}, 0.03)
        etf_rows = [(d, p * 0.002) for d, p in adj if d >= self.listed]
        _write(self.dir, "sh510300", etf_rows)
        self.etf_rows = etf_rows

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _lineage(self, sem):
        series = engine.load_series(codes=["sh510300"], data_dir=self.dir,
                                    semantics=sem)
        facts = engine.proxy_facts(self.dir)
        return series, engine.asset_lineage(series, facts.get("candidates") or [])

    def test_a_stitched_proxy_row_says_it_is_a_proxy(self):
        series, lineage = self._lineage("reconstructed")
        rows = lineage["sh510300"]
        proxied = [d for d, p in rows if p == provenance.PROVENANCE_PROXY]
        self.assertTrue(proxied, "代理接上的那段没有标成 proxy")
        self.assertTrue(all(d < self.listed for d in proxied))

    def test_a_real_row_says_it_is_actual(self):
        _series, lineage = self._lineage("reconstructed")
        rows = lineage["sh510300"]
        actual = [d for d, p in rows if p == provenance.PROVENANCE_ACTUAL]
        self.assertTrue(actual)
        self.assertTrue(all(d >= self.listed for d in actual))

    def test_a_dividend_adjusted_row_says_it_is_synthetic(self):
        """有分红近似的标的，那段价格不是交易所原报价 → synthetic。"""
        series = engine.load_series(codes=["usSPY.OQ"], data_dir=self.dir,
                                    semantics="reconstructed")
        # 缓存里没有这个标的，load_series 会跳过它；这里直接验证规则本身
        self.assertEqual(series, {})
        facts = [{"code": "usSPY.OQ", "status": "accepted",
                  "trusted_start": "2024-01-02"}]
        lineage = engine.asset_lineage({"usSPY.OQ": [("2024-01-02", 1.0)]}, facts)
        self.assertEqual(lineage["usSPY.OQ"][0][1],
                         provenance.PROVENANCE_SYNTHETIC)

    def test_the_lineage_counts_add_up(self):
        series, lineage = self._lineage("reconstructed")
        rows = lineage["sh510300"]
        counts = provenance.lineage_counts(rows)
        self.assertEqual(sum(counts.values()), len(rows))
        self.assertEqual(counts.get(provenance.PROVENANCE_PROXY, 0),
                         len(series["sh510300"]) - len(self.etf_rows))

    def test_the_lineage_is_summarised_into_segments(self):
        _series, lineage = self._lineage("reconstructed")
        segs = provenance.summarize_lineage(lineage["sh510300"])
        self.assertTrue(segs)
        self.assertEqual(sum(s.rows for s in segs), len(lineage["sh510300"]))
        # 相邻同源合并 → 代理段与真实段各一段
        kinds = [s.provenance for s in segs]
        self.assertEqual(kinds, [provenance.PROVENANCE_PROXY,
                                 provenance.PROVENANCE_ACTUAL])


class TestTheSemanticsSwitch(unittest.TestCase):
    """换语义 = 换"这份回测声称是什么"，不是换个开关。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-sem-")
        self.dates = _dates("2010-01-04", 900)
        self.listed = self.dates[600]
        raw = _grow(self.dates, 1000.0, 0.03)
        _write(self.dir, "ixsh000300", raw)
        adj = proxy._proxy_prices("ixsh000300", self.dir, {}, 0.03)
        _write(self.dir, "sh510300",
               [(d, p * 0.002) for d, p in adj if d >= self.listed])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_the_reconstructed_semantics_stitches_the_proxy(self):
        series = engine.load_series(codes=["sh510300"], data_dir=self.dir,
                                    semantics="reconstructed")
        first = series["sh510300"][0][0]
        self.assertLess(first, self.listed)

    def test_the_point_in_time_semantics_refuses_the_proxy(self):
        series = engine.load_series(codes=["sh510300"], data_dir=self.dir,
                                    semantics="point_in_time")
        first = series["sh510300"][0][0]
        self.assertGreaterEqual(first, self.listed)

    def test_the_investable_semantics_agrees_with_the_point_in_time_one(self):
        """在今天的缓存里两者落到同一批行 —— 差别在声明强度，不在数字。"""
        investable = engine.load_series(codes=["sh510300"], data_dir=self.dir,
                                        semantics="investable")
        pit = engine.load_series(codes=["sh510300"], data_dir=self.dir,
                                 semantics="point_in_time")
        self.assertEqual(investable, pit)

    def test_the_semantics_do_not_change_the_default_numbers(self):
        """默认口径必须与重建口径逐字一致（今天的报告不许动）。"""
        default = engine.load_series(codes=["sh510300"], data_dir=self.dir)
        explicit = engine.load_series(codes=["sh510300"], data_dir=self.dir,
                                      semantics="reconstructed")
        self.assertEqual(default, explicit)


class TestTheLandingKeepsTheProvenance(unittest.TestCase):
    """落地层：一批行情的来源可以逐行不一样。"""

    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.landing = QuoteLanding(self.db)

    def tearDown(self):
        self.db.close()

    def test_a_row_can_carry_its_own_provenance(self):
        rows = [_row("2024-01-01", 3.5), _row("2024-01-02", 3.6),
                _row("2024-01-03", 3.7)]
        self.landing.land("sh510300", rows,
                          row_provenance={"2024-01-03": provenance.PROVENANCE_PROXY})
        got = {q.quote_date.isoformat(): q.provenance
               for q in self.landing.quotes_for("sh510300")}
        self.assertEqual(got["2024-01-01"], provenance.PROVENANCE_ACTUAL)
        self.assertEqual(got["2024-01-03"], provenance.PROVENANCE_PROXY)

    def test_an_unknown_provenance_is_refused(self):
        with self.assertRaises(ValidationError):
            self.landing.land("sh510300", [_row("2024-01-01", 3.5)],
                              provenance="bogus")

    def test_an_unknown_row_provenance_is_refused(self):
        with self.assertRaises(ValidationError):
            self.landing.land("sh510300", [_row("2024-01-01", 3.5)],
                              row_provenance={"2024-01-01": "bogus"})

    def test_a_refused_landing_leaves_nothing_behind(self):
        """写错的来源标记必须在**碰库之前**被拒。

        领域模型那层也会拦，但那一层是在建完标的之后才拦的 ——
        如果只有领域模型在把关，一次写错的落地就会在库里留下半个标的。
        落地层这道闸的意义就是：**先问，再动**。
        """
        with self.assertRaises(ValidationError):
            self.landing.land("sh510300", [_row("2024-01-01", 3.5)],
                              provenance="bogus")
        self.assertIsNone(
            self.landing.instruments.get_by_symbol("cn", "sh510300"))
        self.assertEqual(self.landing.quotes_for("sh510300"), [])

    def test_the_landing_counts_the_provenance(self):
        rows = [_row("2024-01-01", 3.5), _row("2024-01-02", 3.6),
                _row("2024-01-03", 3.7)]
        result = self.landing.land(
            "sh510300", rows,
            row_provenance={"2024-01-03": provenance.PROVENANCE_PROXY})
        self.assertEqual(result.provenance_counts,
                         {provenance.PROVENANCE_ACTUAL: 2,
                          provenance.PROVENANCE_PROXY: 1})


class TestTheLandingIsWired(unittest.TestCase):
    """引擎算出来的那一串，要真的落进库（Phase 4d 的最后一步）。

    落地层一直有能力逐行标来源，但**运行路径上没有人调它** ——
    代理段和合成段至今只活在报告的 ``lineage`` 段里，库里查不到。
    这一组测试盯的就是这条线：报告里说那一行是什么来源，库里那行就是什么来源。
    """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vlab-land-")
        self.dates = _dates("2010-01-04", 900)
        self.listed = self.dates[600]
        raw = _grow(self.dates, 1000.0, 0.03)
        _write(self.dir, "ixsh000300", raw)
        adj = proxy._proxy_prices("ixsh000300", self.dir, {}, 0.03)
        _write(self.dir, "sh510300",
               [(d, p * 0.002) for d, p in adj if d >= self.listed])
        # 汇率缓存：没有它，美元标的换不出人民币价（缺汇率的日子不接进序列）
        _write(self.dir, "fx_usdcny", [(d, 7.0) for d in self.dates])
        _write(self.dir, "usSPY.OQ", [(d, 100.0 + i) for i, d in
                                     enumerate(self.dates[600:])])
        self.db = Database(":memory:")
        self.db.migrate()

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _land(self, semantics="reconstructed", codes=("sh510300",)):
        from vlab.application.market_data import land_engine_series
        series = engine.load_series(codes=list(codes), data_dir=self.dir,
                                    semantics=semantics)
        facts = engine.proxy_facts(self.dir)
        lineage = engine.asset_lineage(series, facts.get("candidates") or [])
        summary = land_engine_series(self.db, series, lineage,
                                     currencies=engine.ASSET_CURRENCY)
        return series, lineage, summary

    def _quotes(self, symbol="sh510300"):
        return QuoteLanding(self.db).quotes_for(symbol)

    def test_the_landed_prices_are_the_engine_prices(self):
        """库里的数字与引擎算出来的**逐行相等** —— 中间没有第二次口径。"""
        series, _lineage, _summary = self._land()
        got = {q.quote_date.isoformat(): q.price for q in self._quotes()}
        want = {d: float(px) for d, px in series["sh510300"]}
        self.assertEqual(sorted(got), sorted(want))
        for d, px in want.items():
            self.assertAlmostEqual(float(got[d]), px, places=8)

    def test_the_proxy_rows_are_landed_as_proxy(self):
        series, lineage, summary = self._land()
        got = {q.quote_date.isoformat(): q.provenance
               for q in self._quotes()}
        want = dict(lineage["sh510300"])
        self.assertEqual(sorted(got), sorted(want))
        proxy_rows = [d for d, p in want.items()
                      if p == provenance.PROVENANCE_PROXY]
        actual_rows = [d for d, p in want.items()
                       if p == provenance.PROVENANCE_ACTUAL]
        self.assertTrue(proxy_rows, "这个合成数据里没有代理段，测不出东西")
        self.assertTrue(all(got[d] == provenance.PROVENANCE_PROXY
                            for d in proxy_rows))
        self.assertTrue(all(got[d] == provenance.PROVENANCE_ACTUAL
                            for d in actual_rows))
        self.assertEqual(
            summary["by_provenance"].get(provenance.PROVENANCE_PROXY, 0),
            len(proxy_rows),
        )

    def test_the_native_currency_goes_to_the_instrument(self):
        """标的的原币与报价的单位是两件事，不许混。"""
        self._land(codes=("sh510300", "usSPY.OQ"))
        landing = QuoteLanding(self.db)
        inst = landing.instruments.get_by_symbol("us", "usSPY.OQ")
        self.assertEqual(inst.currency, "USD")
        quotes = landing.quotes_for("usSPY.OQ")
        self.assertTrue(quotes)
        self.assertEqual({q.currency for q in quotes}, {"CNY"})

    def test_landing_twice_does_not_double_the_rows(self):
        self._land()
        n1 = len(self._quotes())
        self._land()
        self.assertEqual(len(self._quotes()), n1)

    def test_a_shorter_series_replaces_the_old_rows(self):
        """行情是派生数据：重算之后不留上一代的残留行。

        留着的话，库里会有一批报告里已经没有的价格 —— 查库的人
        拿到的数字，回测其实没用过。
        """
        from vlab.application.market_data import land_engine_series
        landing = QuoteLanding(self.db)
        landing.land("sh510300",
                     [_row("2024-01-01", 3.5), _row("2024-01-02", 3.6)])
        self.assertEqual(len(landing.quotes_for("sh510300")), 2)
        land_engine_series(self.db, {"sh510300": [("2024-01-02", 3.6)]})
        got = landing.quotes_for("sh510300")
        self.assertEqual([q.quote_date.isoformat() for q in got], ["2024-01-02"])

    def test_the_landing_summary_adds_up(self):
        _series, _lineage, summary = self._land()
        rows = sum(v["quotes"] for v in summary["symbols"].values())
        self.assertEqual(rows, summary["n_quotes"])
        self.assertEqual(sum(summary["by_provenance"].values()),
                         summary["n_quotes"])
        self.assertEqual(summary["n_quotes"], len(self._quotes()))

    def test_the_point_in_time_semantics_lands_no_proxy_row(self):
        """时点口径不许有代理行 —— 库里也得看得出来。"""
        self._land(semantics="point_in_time")
        got = {q.provenance for q in self._quotes()}
        self.assertNotIn(provenance.PROVENANCE_PROXY, got)

    def test_a_refused_landing_leaves_nothing_behind(self):
        """一次被拒的落地不许在库里留下半个标的。

        落地层自己的闸在**碰库之前**就报错（写错的来源标记）；
        这一层要保证的是：**标的也不会先被建出来**。
        建标的动作必须和报价在同一个事务里 ——
        否则库里会剩一个"有标的、没有报价"的空壳。
        """
        from vlab.application.market_data import land_engine_series
        from vlab.core.errors import ValidationError
        landing = QuoteLanding(self.db)
        with self.assertRaises(ValidationError):
            land_engine_series(
                self.db,
                {"sh510300": [("2024-01-02", 3.6)]},
                lineage={"sh510300": [("2024-01-02", "not_a_provenance")]},
            )
        self.assertIsNone(landing.instruments.get_by_symbol("cn", "sh510300"))
        self.assertEqual(landing.quotes_for("sh510300"), [])

    def test_the_command_lands_into_a_database(self):
        """``python3 -m vlab land`` 这条路也要真的落库。"""
        import argparse
        import contextlib
        import io

        import vlab.cli as cli
        db_path = os.path.join(self.dir, "out.db")
        args = argparse.Namespace(db=db_path, semantics="reconstructed")
        old = cli.DATA_DIR
        cli.DATA_DIR = self.dir
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = cli.cmd_land(args)
        finally:
            cli.DATA_DIR = old
        self.assertEqual(rc, 0)
        db = Database(db_path)
        try:
            conn = db.connection
            n = conn.execute("SELECT COUNT(*) FROM market_quotes").fetchone()[0]
            kinds = {r[0] for r in conn.execute(
                "SELECT DISTINCT provenance FROM market_quotes")}
        finally:
            db.close()
        self.assertGreater(n, 0)
        self.assertIn(provenance.PROVENANCE_PROXY, kinds)


class TestTheDisclosure(unittest.TestCase):
    """报告里必须说清楚：长窗口是重建，不是时点。"""

    def _pit(self, n_proxy_rows=7627):
        return {
            "windows": {
                "B": {
                    "key": "B", "label": "长口径", "label_en": "Long window",
                    "days": 4782,
                    "reconstructed": {"cagr": 0.0503, "maxdd": -0.1008,
                                      "sharpe": 0.541, "total": 1.617,
                                      "start": "2008-07-01", "end": "2026-11-27"},
                    "point_in_time": {"cagr": 0.0425, "maxdd": -0.0967,
                                      "sharpe": 0.456, "total": 1.259,
                                      "start": "2008-07-01", "end": "2026-11-27"},
                    "delta": {"cagr": -0.0078, "maxdd": 0.0041,
                              "sharpe": -0.084, "total": -0.358},
                }
            },
            "n_proxy_rows": n_proxy_rows,
        }

    def _lineage(self):
        return {
            "n_rows": 94529,
            "totals": {"actual": 54787, "synthetic": 32115, "proxy": 7627},
        }

    def test_the_methodology_says_the_long_window_is_a_reconstruction(self):
        from vlab import report
        item = report._methodology_point_in_time(self._pit(), self._lineage())
        self.assertIsNotNone(item)
        self.assertIn("重建", item["detail_zh"])
        self.assertIn("point-in-time", item["detail_en"])
        self.assertIn("-0.78%", item["detail_zh"])
        self.assertEqual(item["status"], "warn")

    def test_the_methodology_is_quiet_when_there_is_no_proxy(self):
        from vlab import report
        item = report._methodology_point_in_time(self._pit(n_proxy_rows=0),
                                                 self._lineage())
        self.assertEqual(item["status"], "pass")

    def test_the_methodology_names_the_row_provenance_counts(self):
        from vlab import report
        item = report._methodology_point_in_time(self._pit(), self._lineage())
        self.assertIn("94529", item["detail_zh"])
        self.assertIn("94529", item["detail_en"])


class TestTheRealNumbers(unittest.TestCase):
    """本地有行情缓存时，量出"长窗口里有多少来自后见之明"。"""

    def test_the_long_window_gap_is_measured(self):
        from vlab import report
        data_dir = engine.default_data_dir()
        if not os.path.isdir(data_dir):
            self.skipTest("本地没有行情缓存（CI 不带 data/）")
        series = engine.load_series(data_dir=data_dir)
        pit_series = engine.load_series(data_dir=data_dir,
                                        semantics="point_in_time")
        rep = report.build_report(series, data_dir=data_dir,
                                  pit_series=pit_series)
        pit = rep.get("point_in_time")
        self.assertIsNotNone(pit, msg="报告里没有时点对照段")
        wins = pit.get("windows") or {}
        self.assertTrue(wins)
        long_key = max(wins, key=lambda k: wins[k].get("days") or 0)
        long_win = wins[long_key]
        # 重建口径用了代理 → 它的年化不该低于时点口径（长窗口里代理段是上涨的）
        self.assertGreater(long_win["reconstructed"]["cagr"],
                           long_win["point_in_time"]["cagr"])
        self.assertGreater(pit["n_proxy_rows"], 0)


if __name__ == "__main__":
    unittest.main()
