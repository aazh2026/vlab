# -*- coding: utf-8 -*-
"""数据抓取层的回归测试（不联网，用固定的响应样本）。

这一层曾经**一次都没被测过**，于是：Yahoo 兜底汇率源里引用了从未定义的
``ts`` / ``closes``，每次运行都抛 NameError，被上层吞成"抓取失败"，
汇率悄悄消失 —— 而"美元资产已折算成人民币"这句话还印在报告里。

所以这里只钉三件事，全部**离线**：

* 固定响应能不能被解析出来（解析错了 = 数据源白抓）；
* 兜底链有没有真的接上（主源挂了，兜底源要顶上）；
* 抓取失败的时候，旧缓存有没有被保住（"不会产生半截数据"这句话
  是 docstring 里的承诺，值得用测试钉住）；
* 汇率的**来源**被记下来了（文档里"汇率来自哪里"曾经写死成 Yahoo，
  而实际抓的是 ECB 参考汇率 —— 写死的来源会变成谎话）。
"""

import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"),
)

from vlab import datasource, engine, proxy, report  # noqa: E402


class _FakeClock:
    """替换掉 datasource 里的 time：测试不该真的睡。"""

    def sleep(self, *a, **k):
        pass

    def time(self):
        return 0.0


def _chart_payload(timestamps, closes):
    """一份 Yahoo chart 接口的响应样本（结构照抄真实返回）。"""
    return json.dumps({"chart": {"result": [{
        "timestamp": timestamps,
        "indicators": {"quote": [{"close": closes}]},
    }]}})


class TestTheYahooFallbackActuallyParses(unittest.TestCase):
    """Yahoo 兜底汇率源曾经**根本跑不通**（引用了没定义的 ts/closes）。"""

    def test_it_reads_the_prices_out_of_the_chart_payload(self):
        payload = _chart_payload([1704067200, 1704153600], [7.10, 7.12])
        with mock.patch.object(datasource, "_curl",
                               side_effect=lambda url, referer=None: payload), \
             mock.patch.object(datasource, "time", _FakeClock()):
            rows = datasource.yahoo_fx("CNY=X", start="2023-01-01")
        self.assertEqual([r["d"] for r in rows], ["2024-01-01", "2024-01-02"])
        self.assertAlmostEqual(rows[0]["c"], 7.10)
        self.assertAlmostEqual(rows[1]["c"], 7.12)
        # 汇率序列没有高开低收：四个价一样
        self.assertEqual(rows[0]["o"], rows[0]["h"])
        self.assertEqual(rows[0]["h"], rows[0]["l"])

    def test_it_skips_the_days_the_source_has_no_price_for(self):
        """收盘价里混着 null（停牌/缺数）是常事，不能因此错位一天。"""
        payload = _chart_payload([1704067200, 1704153600, 1704240000],
                                 [7.10, None, 7.12])
        with mock.patch.object(datasource, "_curl",
                               side_effect=lambda url, referer=None: payload), \
             mock.patch.object(datasource, "time", _FakeClock()):
            rows = datasource.yahoo_fx("CNY=X", start="2023-01-01")
        self.assertEqual([r["d"] for r in rows], ["2024-01-01", "2024-01-03"])

    def test_it_gives_up_instead_of_guessing(self):
        """源一直返回垃圾时，返回空序列 —— 而不是把垃圾当价格。"""
        with mock.patch.object(datasource, "_curl",
                               side_effect=lambda url, referer=None: "<html>403</html>"), \
             mock.patch.object(datasource, "time", _FakeClock()):
            rows = datasource.yahoo_fx("CNY=X", start="2023-01-01")
        self.assertEqual(rows, [])

    def test_the_fx_fetch_really_falls_back_to_yahoo(self):
        """主源（frankfurter）拿不满 200 条时，兜底源必须真的顶上。"""
        payload = _chart_payload([1704067200, 1704153600], [7.10, 7.12])
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(datasource, "frankfurter_fx",
                                   return_value=[]), \
                 mock.patch.object(datasource, "_curl",
                                   side_effect=lambda url, referer=None: payload), \
                 mock.patch.object(datasource, "time", _FakeClock()):
                rows = datasource.fetch_fx(td, start="2023-01-01")
            self.assertEqual(len(rows), 2)
            path = os.path.join(td, "fx_usdcny.json")
            self.assertTrue(os.path.exists(path), msg="兜底拿到的汇率没有落盘")
            with open(path) as f:
                self.assertEqual(len(json.load(f)), 2)


class TestTheFxSourceIsRecorded(unittest.TestCase):
    """汇率来自哪个源，必须**记下来** —— 文档里那句话是算出来的。

    曾经写死成 "Yahoo `CNY=X`"，而实际抓的一直是 ECB 参考汇率。
    两者的数字不同、性格也不同（ECB 只在工作日更新，Yahoo 是离岸价）。
    写死的来源比不写更糟：读者会照着它去核对，核对不上就以为数据坏了。
    """

    def _rows(self, n):
        return [{"d": "2023-01-%02d" % (i + 1), "o": 7.0, "c": 7.0,
                 "h": 7.0, "l": 7.0, "v": 0.0} for i in range(n)]

    def test_the_primary_source_is_recorded_as_ecb(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(datasource, "frankfurter_fx",
                                   side_effect=lambda *a, **k: self._rows(300)):
                datasource.fetch_fx(td, start="2023-01-01")
            meta = engine.load_fx_meta(td)
        self.assertEqual(meta.get("source"), "ecb")
        self.assertEqual(meta.get("n_points"), 300)

    def test_the_fallback_source_is_recorded_as_yahoo(self):
        payload = _chart_payload([1704067200, 1704153600], [7.10, 7.12])
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(datasource, "frankfurter_fx",
                                   return_value=[]), \
                 mock.patch.object(datasource, "_curl",
                                   side_effect=lambda url, referer=None: payload), \
                 mock.patch.object(datasource, "time", _FakeClock()):
                datasource.fetch_fx(td, start="2023-01-01")
            meta = engine.load_fx_meta(td)
        self.assertEqual(meta.get("source"), "yahoo")

    def test_an_old_cache_has_no_source_rather_than_a_guessed_one(self):
        """旧缓存没有来源文件时，来源是"未知" —— 不是猜一个。"""
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "fx_usdcny.json"), "w") as f:
                json.dump(self._rows(3), f)
            meta = engine.load_fx_meta(td)
        self.assertEqual(meta, {})

    def test_the_report_and_the_docs_agree_with_the_recorded_source(self):
        """报告里的来源要能一路走到文档里那句声明。"""
        from vlab import report
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, "fx_usdcny.json"), "w") as f:
                json.dump(self._rows(3), f)
            with open(os.path.join(td, "fx_usdcny_meta.json"), "w") as f:
                json.dump({"source": "ecb", "n_points": 3}, f)
            facts = report._fx_facts(td)
        self.assertEqual(facts.get("source"), "ecb")
        self.assertEqual(facts.get("n_points"), 3)


class TestAFailedFetchKeepsTheOldCache(unittest.TestCase):
    """docstring 的承诺：上游限流时回退到缓存，**不会产生半截数据**。"""

    def test_a_broken_source_does_not_overwrite_the_cache(self):
        original = [{"d": "2020-01-02", "o": 1.0, "c": 1.0,
                     "h": 1.0, "l": 1.0, "v": 1.0}]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sh510300.json")
            with open(path, "w") as f:
                json.dump(original, f)
            with mock.patch.object(datasource, "_curl",
                                   side_effect=lambda url, referer=None: ""), \
                 mock.patch.object(datasource, "time", _FakeClock()):
                rows = datasource.fetch("sh510300", td, force=True)
            self.assertEqual(rows, [], msg="源坏了却报告抓到了数据")
            with open(path) as f:
                self.assertEqual(json.load(f), original,
                                 msg="抓取失败却把旧缓存写坏了")


class TestThePaginationWalksBackToTheStart(unittest.TestCase):
    """腾讯单页最多 800 条 —— 不向前翻页就只剩最近一段历史。"""

    def test_it_asks_for_older_pages_until_it_reaches_the_start(self):
        calls = []

        def fake_curl(url, referer=None):
            calls.append(url)
            end = url.split(",")[3]
            if end == "2099-12-31":
                # 第一页：最近的一段
                return json.dumps({"data": {"sh510300": {"qfqday": [
                    ["2019-12-30", "1", "1", "1", "1", "1"],
                    ["2019-12-31", "1", "1", "1", "1", "1"],
                    ["2020-01-01", "1", "1", "1", "1", "1"]]}}})
            # 往回翻到的更老的一页
            return json.dumps({"data": {"sh510300": {"qfqday": [
                ["2019-01-01", "1", "1", "1", "1", "1"]]}}})

        with mock.patch.object(datasource, "_curl", side_effect=fake_curl), \
             mock.patch.object(datasource, "time", _FakeClock()):
            rows = datasource.tencent_ashare("sh510300", start="2019-06-01")

        self.assertGreaterEqual(len(calls), 2, msg="没有向前翻页")
        self.assertEqual([r["d"] for r in rows],
                         ["2019-12-30", "2019-12-31", "2020-01-01"])
        # start 之前的行不要（引擎只认窗口内的数据）
        self.assertTrue(all(r["d"] >= "2019-06-01" for r in rows))


class TestTheProvenanceHasAnEnglishTwin(unittest.TestCase):
    """面板新加了一节「数据来源与覆盖」，但溯源的备注是中文散文。

    EN 模式**不许露汉字**（``browser_check.js`` 里有守卫），所以每条备注
    都配了一份英文孪生。这里钉三件事：

    * 孪生**存在**（``notes`` 与 ``notes_en`` 一一对应，长度相同）；
    * 孪生**不含汉字**（否则英文页面上会露出半场中文）；
    * 词表**覆盖得全**（新增一个原因码却忘了配英文，页面上就会空一句）。

    漏一条的后果不是"不好看"：英文读者会看到一行没人解释的
    "cache missing"，或者一句被截断的中文 —— 比没有这一节更糟。
    """

    CJK = re.compile(r"[\u4e00-\u9fff]")

    def _rows(self, series=None, proxy_report=None, dq=None):
        with tempfile.TemporaryDirectory() as td:
            return report._universe_table(
                series or {}, proxy_report or {}, dq or {}, data_dir=td)

    def test_every_universe_row_carries_an_english_twin(self):
        rows = self._rows()
        self.assertEqual(len(rows), len(engine.UNIVERSE))
        for r in rows:
            self.assertTrue(r.get("name_en"),
                            msg=f"{r['code']} 缺 name_en")
            self.assertTrue(r.get("class_en"),
                            msg=f"{r['code']} 缺 class_en")
            self.assertEqual(len(r.get("notes") or []),
                             len(r.get("notes_en") or []),
                             msg=f"{r['code']} 的中英文备注条数对不上："
                                 f"{r.get('notes')} vs {r.get('notes_en')}")
            self.assertEqual(r.get("note_en"), "; ".join(r.get("notes_en") or []))

    def test_the_english_twins_hold_no_chinese(self):
        for r in self._rows():
            for key in ("name_en", "class_en", "note_en"):
                val = r.get(key) or ""
                self.assertFalse(self.CJK.search(val),
                                 msg=f"{r['code']} 的 {key} 里还有中文：{val}")
            for note in r.get("notes_en") or []:
                self.assertFalse(self.CJK.search(note),
                                 msg=f"{r['code']} 的英文备注里还有中文：{note}")

    def test_a_rejected_proxy_is_explained_in_english_too(self):
        rows = self._rows(proxy_report={"candidates": [
            {"code": "sh510300", "proxy": "ixsh000300", "status": "rejected",
             "reason": "年度收益差太大", "reason_en": "annual return gap is too wide"},
        ]})
        hit = [r for r in rows if r["code"] == "sh510300"]
        self.assertEqual(len(hit), 1)
        note_en = hit[0]["note_en"]
        self.assertIn("proxy rejected", note_en)
        self.assertFalse(self.CJK.search(note_en),
                         msg=f"英文备注里还有中文：{note_en}")

    def test_the_label_books_cover_every_key_they_translate(self):
        pairs = [
            ("CLASS_LABELS", engine.CLASS_LABELS_ZH, engine.CLASS_LABELS_EN),
            ("CACHE_REASONS", engine.CACHE_REASONS_ZH, engine.CACHE_REASONS_EN),
            ("NO_PROXY", proxy.NO_PROXY, proxy.NO_PROXY_EN),
        ]
        for name, zh, en in pairs:
            self.assertEqual(set(zh), set(en),
                             msg=f"{name} 的中英词表键对不上："
                                 f"少了 {sorted(set(zh) - set(en))}")
            for k, v in en.items():
                self.assertFalse(self.CJK.search(v),
                                 msg=f"{name}[{k}] 的英文里还有中文：{v}")
        missing = [c for c, *_ in engine.UNIVERSE
                   if c not in engine.ASSET_NAMES_EN]
        self.assertFalse(missing, msg=f"这些标的没有英文名：{missing}")

    def test_the_cache_diagnosis_names_the_reason_in_english(self):
        with tempfile.TemporaryDirectory() as td:
            # 一个空文件 → 理由是 "empty"
            with open(os.path.join(td, "sh510300.json"), "w") as f:
                json.dump([], f)
            diag = engine.cache_diagnostics(data_dir=td,
                                           codes=["sh510300", "sh518880"])
        by_code = {u["code"]: u for u in diag["unusable"]}
        self.assertEqual(sorted(by_code), ["sh510300", "sh518880"])
        for code, u in by_code.items():
            self.assertTrue(u.get("reason_en"), msg=f"{code} 缺 reason_en")
            self.assertFalse(self.CJK.search(u["reason_en"]),
                             msg=f"{code} 的英文理由里还有中文：{u['reason_en']}")
            self.assertTrue(u.get("name_en"), msg=f"{code} 缺 name_en")


if __name__ == "__main__":
    unittest.main(verbosity=2)
