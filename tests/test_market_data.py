# -*- coding: utf-8 -*-
"""行情落地层：缓存的覆盖闸、原子写，以及 ``market_quotes`` 的落地。

这一组测试钉住 Phase 4a 的**数据纪律**：

* **缓存永远不许变短。** 一个刚出故障的源返回 4000 行，也不能把 6514 行的
  历史截短 —— 这是第二轮外部审查抓到的洞。
* **接缝跳变要挡。** 新旧两批数据不是一个口径时，宁可不合并，
  也不能在缓存里造出一个假跳变。
* **写盘是原子的。** 写到一半被杀，磁盘上留下的还是完整的旧文件。
* **脏数据不删，打标隔离。** 前复权伪影标 ``QUARANTINED``、跳变日标
  ``SUSPECT``，历史全部留在 ``market_quotes`` 里。
* **没有价格的行不进库**，但要在质量报告里说清楚有多少行。

**如何运行**::

    python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab import datasource  # noqa: E402
from vlab.core import quality  # noqa: E402
from vlab.core.provenance import (  # noqa: E402
    PROVENANCE_ACTUAL,
    PROVENANCE_PROXY,
    QUALITY_OK,
    QUALITY_QUARANTINED,
    QUALITY_SUSPECT,
)
from vlab.infrastructure.database.connection import Database  # noqa: E402
from vlab.infrastructure.market_data import (  # noqa: E402
    QuoteLanding,
    coverage_of,
    merge_rows,
    read_cache,
    save_cache,
    seam_jump,
    write_json_atomic,
)


def _row(day, close, open_=None, high=None, low=None, volume=1.0):
    """一行日线（与 datasource 的行格式一致）。"""
    return {
        "d": day,
        "o": float(open_ if open_ is not None else close),
        "c": float(close),
        "h": float(high if high is not None else close),
        "l": float(low if low is not None else close),
        "v": float(volume),
    }


def _series(days, price=100.0, step=0.0):
    """一段连续上涨/平稳的日线。"""
    out = []
    for i, day in enumerate(days):
        out.append(_row(day, price + step * i))
    return out


def _days(start, n):
    """从 ``start`` 起连续 n 天（纯算日期，不看交易日）。"""
    from datetime import date as _date, timedelta

    d0 = _date.fromisoformat(start)
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


class TestTheCacheNeverShrinks(unittest.TestCase):
    """覆盖闸的核心承诺：短历史覆盖不了长历史。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "usSPY_OQ.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_short_history_does_not_overwrite_a_long_one(self):
        """核心 Gate：4000 行的新数据不能截断 6514 行的历史。"""
        long_history = _series(_days("2024-01-01", 300), price=100.0)
        save_cache(self.path, long_history)
        short_history = _series(_days("2024-01-01", 100), price=100.0)
        outcome = save_cache(self.path, short_history)
        cached = read_cache(self.path)
        self.assertEqual(len(cached), 300, msg="缓存被短历史截短了")
        self.assertEqual(outcome.reason, "unchanged")
        self.assertFalse(outcome.written)
        self.assertEqual(outcome.added, 0)

    def test_the_detail_says_why_the_cache_was_kept(self):
        """拒绝覆盖要**说人话** —— 报告里直接用这句话。"""
        save_cache(self.path, _series(_days("2024-01-01", 300)))
        outcome = save_cache(self.path, _series(_days("2024-01-01", 100)))
        self.assertIn("不会覆盖", outcome.detail)
        self.assertIn("100", outcome.detail)

    def test_the_same_day_keeps_the_old_value(self):
        """同一天旧值保留 —— 缓存内部始终是同一个复权版本。"""
        save_cache(self.path, [_row("2024-01-02", 100.0)])
        outcome = save_cache(self.path, [_row("2024-01-02", 999.0)])
        cached = read_cache(self.path)
        self.assertEqual(len(cached), 1)
        self.assertEqual(cached[0]["c"], 100.0, msg="同一天被新值顶掉了")

    def test_new_days_are_added(self):
        """新数据只补缺的日子 —— 缓存只增不减。"""
        save_cache(self.path, _series(_days("2024-01-01", 10)))
        outcome = save_cache(self.path, _series(_days("2024-01-08", 10)))
        self.assertTrue(outcome.written)
        self.assertEqual(outcome.added, 7)
        self.assertEqual(len(read_cache(self.path)), 17)

    def test_an_empty_cache_takes_the_new_data(self):
        outcome = save_cache(self.path, _series(_days("2024-01-01", 5)))
        self.assertTrue(outcome.written)
        self.assertEqual(outcome.reason, "no_cache")
        self.assertEqual(len(read_cache(self.path)), 5)

    def test_no_new_data_keeps_the_cache(self):
        save_cache(self.path, _series(_days("2024-01-01", 5)))
        outcome = save_cache(self.path, [])
        self.assertFalse(outcome.written)
        self.assertEqual(outcome.reason, "no_rows")
        self.assertEqual(len(read_cache(self.path)), 5)

    def test_the_coverage_is_reported(self):
        save_cache(self.path, _series(_days("2024-01-01", 5)))
        cov = coverage_of(read_cache(self.path))
        self.assertEqual(cov.n, 5)
        self.assertEqual(cov.first, "2024-01-01")
        self.assertEqual(cov.last, "2024-01-05")

    def test_merge_keeps_the_old_value_and_counts_the_new_days(self):
        merged, added = merge_rows(
            [_row("2024-01-01", 1.0)], [_row("2024-01-01", 2.0), _row("2024-01-02", 3.0)]
        )
        self.assertEqual(added, 1)
        self.assertEqual([r["c"] for r in merged], [1.0, 3.0])


class TestTheSeamGuard(unittest.TestCase):
    """接缝守卫：两个不是同一口径的数据不许硬拼。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "usSPY_OQ.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_jump_at_the_seam_is_refused(self):
        """旧缓存最后一天 100，新数据下一天 10 —— 那是 10:1 拆分，不是行情。"""
        save_cache(self.path, _series(_days("2024-01-01", 5), price=100.0))
        incoming = _series(_days("2024-01-06", 5), price=10.0)
        outcome = save_cache(self.path, incoming)
        self.assertTrue(outcome.refused)
        self.assertEqual(outcome.reason, "refused_seam")
        self.assertFalse(outcome.written)
        self.assertEqual(len(read_cache(self.path)), 5, msg="拒绝合并却还是写了")
        self.assertIn("不是一个口径", outcome.detail)

    def test_a_normal_seam_is_merged(self):
        save_cache(self.path, _series(_days("2024-01-01", 5), price=100.0))
        incoming = _series(_days("2024-01-06", 5), price=101.0)
        outcome = save_cache(self.path, incoming)
        self.assertFalse(outcome.refused)
        self.assertTrue(outcome.written)
        self.assertEqual(len(read_cache(self.path)), 10)

    def test_the_jump_is_measured_at_the_seam(self):
        old = _series(_days("2024-01-01", 5), price=100.0)
        new = _series(_days("2024-01-06", 5), price=10.0)
        jump = seam_jump(old, new)
        self.assertIsNotNone(jump)
        self.assertGreater(jump, quality.IMPOSSIBLE_MOVE)

    def test_no_newer_day_means_no_seam(self):
        old = _series(_days("2024-01-01", 5), price=100.0)
        new = _series(_days("2024-01-01", 3), price=100.0)
        self.assertIsNone(seam_jump(old, new))


class TestTheWriteIsAtomic(unittest.TestCase):
    """写到一半被杀，磁盘上留下的还是完整的旧文件。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "usSPY_OQ.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_failed_write_leaves_the_old_file_intact(self):
        original = _series(_days("2024-01-01", 5))
        write_json_atomic(self.path, original)

        class Boom(Exception):
            pass

        def exploding_dump(payload, f, **kwargs):
            f.write('{"d": "2024-0')  # 写了一半
            raise Boom("磁盘满了")

        with mock.patch("json.dump", side_effect=exploding_dump):
            with self.assertRaises(Boom):
                save_cache(self.path, _series(_days("2024-02-01", 5)))
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), original)

    def test_no_temporary_files_are_left_behind(self):
        save_cache(self.path, _series(_days("2024-01-01", 5)))
        leftovers = [
            n for n in os.listdir(self.tmp.name) if n.startswith(".vlab-cache-")
        ]
        self.assertEqual(leftovers, [], msg="临时文件没清掉：%s" % leftovers)

    def test_a_broken_cache_file_is_treated_as_empty(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{ this is not json")
        self.assertEqual(read_cache(self.path), [])
        outcome = save_cache(self.path, _series(_days("2024-01-01", 3)))
        self.assertTrue(outcome.written)
        self.assertEqual(len(read_cache(self.path)), 3)


class TestTheLanding(unittest.TestCase):
    """落地层：每一行都变成一条查得到的 ``market_quotes``。"""

    def setUp(self):
        self.db = Database(":memory:")
        self.db.migrate()
        self.landing = QuoteLanding(self.db)

    def tearDown(self):
        self.db.close()

    def test_every_row_becomes_a_quote(self):
        result = self.landing.land(
            "sh510300", _series(_days("2024-01-01", 5), price=3.5)
        )
        self.assertEqual(result.quotes, 5)
        quotes = self.landing.quotes_for("sh510300")
        self.assertEqual(len(quotes), 5)
        self.assertEqual(quotes[0].quote_date, date(2024, 1, 1))
        self.assertEqual(float(quotes[0].price), 3.5)

    def test_the_instrument_and_the_source_are_created(self):
        self.landing.land("sh510300", _series(_days("2024-01-01", 2)), source_id="src:tencent")
        conn = self.db.connection
        inst = conn.execute(
            "SELECT * FROM instruments WHERE symbol = ?", ("sh510300",)
        ).fetchone()
        self.assertIsNotNone(inst)
        self.assertEqual(inst["market"], "cn")
        source = conn.execute(
            "SELECT * FROM data_sources WHERE id = ?", ("src:tencent",)
        ).fetchone()
        self.assertIsNotNone(source)

    def test_landing_twice_does_not_duplicate_rows(self):
        rows = _series(_days("2024-01-01", 5))
        self.landing.land("sh510300", rows)
        self.landing.land("sh510300", rows)
        conn = self.db.connection
        count = conn.execute(
            "SELECT COUNT(*) FROM market_quotes"
        ).fetchone()[0]
        self.assertEqual(count, 5)

    def test_a_row_without_a_price_does_not_enter_the_table(self):
        """非正价既不是报价也不是缺失 —— 它只活在质量报告里。"""
        rows = _series(_days("2024-01-01", 3)) + [_row("2024-01-04", -0.1)]
        result = self.landing.land("sh510300", rows)
        self.assertEqual(result.quotes, 3)
        self.assertEqual(result.skipped_no_price, 1)
        self.assertEqual(result.report.no_price, 1)
        conn = self.db.connection
        count = conn.execute("SELECT COUNT(*) FROM market_quotes").fetchone()[0]
        self.assertEqual(count, 3)

    def test_the_dirty_prefix_is_quarantined_not_deleted(self):
        """前复权伪影那一段：标 QUARANTINED，历史还在库里。"""
        rows = (
            _series(_days("2024-01-01", 3), price=100.0)
            + [_row("2024-01-04", 10.0)]
            + _series(_days("2024-01-05", 2), price=10.0)
        )
        result = self.landing.land("sh510300", rows)
        self.assertEqual(result.report.quarantined, 3)
        self.assertEqual(result.report.suspect, 1)
        self.assertEqual(result.report.ok, 2)
        quotes = self.landing.quotes_for("sh510300")
        statuses = {q.quote_date.isoformat(): q.quality_status for q in quotes}
        self.assertEqual(statuses["2024-01-01"], QUALITY_QUARANTINED)
        self.assertEqual(statuses["2024-01-03"], QUALITY_QUARANTINED)
        self.assertEqual(statuses["2024-01-04"], QUALITY_SUSPECT)
        self.assertEqual(statuses["2024-01-05"], QUALITY_OK)
        self.assertEqual(len(quotes), 6, msg="被隔离的行不该从库里消失")

    def test_a_negative_price_row_is_reported_but_not_stored(self):
        """非正价存不成报价 —— 但它必须在报告里出现。"""
        rows = [_row("2024-01-01", -0.1)] + _series(_days("2024-01-02", 3), price=10.0)
        result = self.landing.land("sh510300", rows)
        self.assertEqual(result.report.no_price, 1)
        self.assertEqual(result.report.quarantined, 1)
        self.assertEqual(result.quotes, 3)
        self.assertEqual(len(self.landing.quotes_for("sh510300")), 3)
        self.assertIn("1 行没有价格", result.detail)

    def test_a_jump_day_is_suspect(self):
        rows = (
            _series(_days("2024-01-01", 3), price=100.0)
            + [_row("2024-01-04", 10.0)]
            + _series(_days("2024-01-05", 2), price=10.0)
        )
        result = self.landing.land("sh510300", rows)
        self.assertGreaterEqual(result.report.suspect, 1)
        quotes = self.landing.quotes_for("sh510300")
        statuses = {q.quote_date.isoformat(): q.quality_status for q in quotes}
        self.assertEqual(statuses["2024-01-04"], QUALITY_SUSPECT)

    def test_the_provenance_is_recorded(self):
        self.landing.land("sh510300", _series(_days("2024-01-01", 2)),
                          provenance=PROVENANCE_PROXY)
        quotes = self.landing.quotes_for("sh510300")
        self.assertEqual(quotes[0].provenance, PROVENANCE_PROXY)

    def test_the_default_provenance_is_actual(self):
        self.landing.land("sh510300", _series(_days("2024-01-01", 2)))
        quotes = self.landing.quotes_for("sh510300")
        self.assertEqual(quotes[0].provenance, PROVENANCE_ACTUAL)

    def test_the_report_says_how_many_rows_are_usable(self):
        rows = _series(_days("2024-01-01", 4), price=100.0)
        result = self.landing.land("sh510300", rows)
        self.assertEqual(result.report.clean_count, 4)
        self.assertIn("可用 4", result.detail)

    def test_reading_does_not_write(self):
        """读路径不该有副作用 —— 没落地过的标的读出空列表，而不是顺手建一行。"""
        self.assertEqual(self.landing.quotes_for("sh510300"), [])
        conn = self.db.connection
        count = conn.execute("SELECT COUNT(*) FROM instruments").fetchone()[0]
        self.assertEqual(count, 0, msg="读函数写了库")


class TestTheEngineAndTheLandingAgree(unittest.TestCase):
    """同一口径：报告里说"从哪天开始干净"，回测里就真的是从哪天开始。"""

    def test_the_cut_is_the_same_number(self):
        from vlab.engine import _sanitize_rows

        rows = (
            [_row("2024-01-01", -0.1)]
            + _series(_days("2024-01-02", 4), price=10.0)
        )
        self.assertEqual(len(_sanitize_rows(rows)), 4)
        self.assertEqual(quality.untrusted_cut(rows), 1)

    def test_a_real_drop_is_not_treated_as_dirty(self):
        from vlab.engine import _sanitize_rows

        rows = [_row("2024-01-01", 100.0), _row("2024-01-02", 70.0)]
        self.assertEqual(len(_sanitize_rows(rows)), 2)
        self.assertEqual(quality.untrusted_cut(rows), 0)


class TestTheFetchUsesTheGate(unittest.TestCase):
    """``datasource.fetch`` 也走同一道闸。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_broken_source_keeps_the_cache(self):
        original = _series(_days("2024-01-01", 3))
        path = os.path.join(self.tmp.name, "sh510300.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(original, f)
        with mock.patch.object(datasource, "_curl", return_value=""):
            rows = datasource.fetch("sh510300", self.tmp.name, force=True)
        self.assertEqual(rows, [])
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), original)

    def test_a_short_new_history_does_not_truncate_the_cache(self):
        """抓回来的数据更短 —— 缓存不许变短。"""
        path = os.path.join(self.tmp.name, "sh510300.json")
        long_history = _series(_days("2024-01-01", 30), price=100.0)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(long_history, f)
        short = _series(_days("2024-01-01", 5), price=100.0)
        with mock.patch.object(datasource, "tencent_ashare", return_value=short), \
                mock.patch.object(datasource, "_curl", return_value=""):
            rows = datasource.fetch("sh510300", self.tmp.name, force=True)
        with open(path, encoding="utf-8") as f:
            cached = json.load(f)
        self.assertEqual(len(cached), 30, msg="缓存被截短了")
        self.assertEqual(len(rows), 30)

    def test_the_cache_keeps_the_raw_rows(self):
        """缓存里存原始行 —— 脏数据不删。"""
        path = os.path.join(self.tmp.name, "sh510300.json")
        raw = [_row("2024-01-01", -0.1)] + _series(_days("2024-01-02", 3), price=10.0)
        with mock.patch.object(datasource, "tencent_ashare", return_value=raw), \
                mock.patch.object(datasource, "_curl", return_value=""):
            rows = datasource.fetch("sh510300", self.tmp.name, force=True)
        with open(path, encoding="utf-8") as f:
            cached = json.load(f)
        self.assertEqual(len(cached), 4, msg="原始行没有被保留")
        self.assertEqual(cached[0]["c"], -0.1)
        self.assertEqual(len(rows), 3, msg="返回的应该是可用段")


class TestTheCliSaysItOutLoud(unittest.TestCase):
    """拒绝合并必须**说出来** —— 用户不能以为数据已经更新过了。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_refused_merge_is_visible(self):
        import argparse
        import io
        from contextlib import redirect_stdout

        from vlab import cli

        path = os.path.join(self.tmp.name, "sh510300.json")
        old = _series(_days("2024-01-01", 5), price=100.0)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(old, f)
        incoming = _series(_days("2024-01-06", 5), price=10.0)

        args = argparse.Namespace(codes=["sh510300"], force=True)
        buf = io.StringIO()
        with mock.patch.object(cli, "DATA_DIR", self.tmp.name), \
                mock.patch.object(datasource, "tencent_ashare", return_value=incoming), \
                mock.patch.object(datasource, "_curl", return_value=""), \
                mock.patch.object(datasource, "fetch_fx", return_value=[]), \
                redirect_stdout(buf):
            cli.cmd_fetch(args)
        out = buf.getvalue()
        self.assertIn("缓存未更新", out)
        self.assertIn("不是一个口径", out)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), old, msg="拒绝合并却还是写了")


if __name__ == "__main__":
    unittest.main()
