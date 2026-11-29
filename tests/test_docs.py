# -*- coding: utf-8 -*-
"""文档声明测试：README 里的测试数字必须是真的 / Doc claims must be true.

**为什么需要这个文件？**

这个项目对外的第一句话就是"全部数字可复现"。如果 README 写着一个
总数、再配一行分类明细，而两行加起来不等于实际测试数，读者只要数
一遍就会发现第一句就在夸张 —— 后面所有数字都不可信了。

这类错误我自己就犯过：改完测试去同步 README，总数改了、手写的
分类明细忘了改，两边当场对不上。

所以这里不用手写常数 —— **现数**：跑一次测试发现（不执行），
按文件分组，再和 README / POST_zh 里的字面数字对比。
"""
import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.dirname(os.path.abspath(__file__))

#: README/POST 里的分类名 -> 对应的测试文件
BREAKDOWN = {
    "策略": "test_regressions",
    "房产": "test_property",
    "有效性": "test_validate",
    "沙盒": "test_sandbox",
    "前后端对拍": "test_parity",
    "代理": "test_proxy",
    "文档": "test_docs",
}

BREAKDOWN_RE = re.compile(
    r"（策略 (\d+) \+ 房产 (\d+) \+ 有效性 (\d+) \+ 沙盒 (\d+) "
    r"\+ 前后端对拍 (\d+) \+ 代理 (\d+) \+ 文档 (\d+)）"
)


def _walk(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _walk(t)
        else:
            yield t


def count_tests():
    """返回 (总数, {模块名: 数量})，只做发现，不执行。"""
    loader = unittest.TestLoader()
    suite = loader.discover(TESTS, pattern="test_*.py")
    per_file = {}
    total = 0
    for t in _walk(suite):
        mod = t.__class__.__module__.rsplit(".", 1)[-1]
        per_file[mod] = per_file.get(mod, 0) + 1
        total += 1
    return total, per_file


class TestDocClaims(unittest.TestCase):
    """README / POST_zh 里关于测试的数字，必须与实际一致。"""

    @classmethod
    def setUpClass(cls):
        cls.total, cls.per_file = count_tests()
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            cls.readme = fh.read()
        with open(os.path.join(ROOT, "docs", "POST_zh.md"), encoding="utf-8") as fh:
            cls.post = fh.read()

    def test_readme_total_is_real(self):
        self.assertIn(f"{self.total} 个测试", self.readme,
                      msg=f"README 里应出现「{self.total} 个测试」")
        self.assertIn(f"tests-{self.total}%20passing", self.readme,
                      msg="README 的 tests 徽章数字应与实际一致")

    def test_readme_breakdown_literally_adds_up(self):
        m = BREAKDOWN_RE.search(self.readme)
        self.assertIsNotNone(m, msg="README 里找不到 `（策略 N + 房产 N + …）` 分类行")
        got = dict(zip(BREAKDOWN, (int(x) for x in m.groups())))
        self.assertEqual(sum(got.values()), self.total,
                         msg=f"分类数字加起来是 {sum(got.values())}，"
                             f"实际是 {self.total} —— README 在夸张")
        for label, mod in BREAKDOWN.items():
            self.assertEqual(got[label], self.per_file.get(mod, 0),
                             msg=f"「{label}」写成 {got[label]}，"
                                 f"{mod} 实际有 {self.per_file.get(mod, 0)} 个")

    def test_breakdown_covers_every_test_file(self):
        """每个测试文件都必须被某个分类覆盖，否则加起来必然对不上。"""
        counted = set(BREAKDOWN.values())
        missing = {m for m in self.per_file if m not in counted}
        self.assertFalse(missing,
                         msg=f"这些测试文件没有归入 README 的分类：{sorted(missing)}")

    def test_post_zh_matches_readme(self):
        self.assertIn(f"{self.total} 个回归测试", self.post,
                      msg=f"POST_zh 里应出现「{self.total} 个回归测试」")
        m = BREAKDOWN_RE.search(self.post)
        self.assertIsNotNone(m, msg="POST_zh 里找不到分类行")
        got = dict(zip(BREAKDOWN, (int(x) for x in m.groups())))
        self.assertEqual(sum(got.values()), self.total,
                         msg="POST_zh 的分类数字加起来不等于实际测试数")


class TestGeneratedNumbersAreFresh(unittest.TestCase):
    """README / POST_zh 里的回测结论数字必须与 docs/report.json 一致。

    **这是同一个坑的第三次。**

    第一次是 README 的测试总数；第二次是面板上的 Sortino 口径；
    第三次是文档里那张"真实结论"表 —— 数字是手抄进去的，数据一刷新
    就开始说谎：面板上写着标普500 年化 13.67%，README 里还写着 13.75%。

    这次不手抄了。``scripts/sync_readme.py`` 按 ``docs/report.json``
    现算并替换标记块；这个测试跑它的 ``--check`` 模式，漂了就红。
    """

    def test_docs_match_report(self):
        script = os.path.join(ROOT, "scripts", "sync_readme.py")
        proc = subprocess.run([sys.executable, script, "--check"],
                              cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0,
                         msg="文档里的回测数字与 docs/report.json 对不上：\n"
                             f"{proc.stdout}{proc.stderr}\n"
                             "跑 `python3 scripts/sync_readme.py` 重新生成。")

    def test_every_generated_block_has_a_marker(self):
        """标记不能被生成过程吃掉 —— 吃掉了下一次就没人更新它。"""
        for rel in ("README.md", os.path.join("docs", "POST_zh.md")):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                text = fh.read()
            for name in ("fix-summary", "post-cagr-row", "post-maxdd-row"):
                if name in ("fix-summary",) and rel != "README.md":
                    continue
                if name.startswith("post-") and rel != os.path.join("docs", "POST_zh.md"):
                    continue
                self.assertIn("<!-- vlab:%s -->" % name, text,
                              msg="%s 里缺少标记 <!-- vlab:%s -->" % (rel, name))

    def test_no_stale_numbers_in_readme_tables(self):
        """README 的策略表里不允许出现 report.json 之外的年化数字。"""
        report_path = os.path.join(ROOT, "docs", "report.json")
        if not os.path.exists(report_path):
            self.skipTest("还没有生成 docs/report.json")
        with open(report_path, encoding="utf-8") as fh:
            rep = json.load(fh)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        rows = [ln for ln in readme.split("\n")
                if ln.startswith("| ") and "%" in ln and "¥" in ln]
        self.assertGreater(len(rows), 10, msg="README 的策略表不见了？")
        for ln in rows:
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if len(cells) < 5:
                continue
            cagr = cells[1].replace("**", "")
            if not cagr.endswith("%"):
                continue
            value = float(cagr[:-1])
            known = any(abs(s["metrics"]["cagr"] * 100.0 - value) < 0.005
                        for w in rep["windows"].values()
                        for s in w["strategies"].values())
            self.assertTrue(known,
                            msg=f"README 里的 {cagr} 不是任何一条策略的年化：{ln}")


class TestUniverseTableIsFresh(unittest.TestCase):
    """README 的资产池表必须逐行等于 docs/report.json 的 universe_table。

    这张表手抄过一次，抄的是**早期缓存的起点**（2014-01-02 那一批）——
    既不是上市日，也不是引擎真正能用的起点。现在它由 ``scripts/sync_readme.py``
    现算生成，这个测试守住"生成结果 == 报告事实"这条线。
    """

    maxDiff = 3000

    @classmethod
    def setUpClass(cls):
        report_path = os.path.join(ROOT, "docs", "report.json")
        if not os.path.exists(report_path):
            raise unittest.SkipTest("还没有生成 docs/report.json")
        with open(report_path, encoding="utf-8") as fh:
            cls.rep = json.load(fh)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            cls.readme = fh.read()

    def _table_rows(self):
        m = re.search(
            r"<!-- vlab:universe-table:start -->\n(.*?)\n"
            r"<!-- vlab:universe-table:end -->",
            self.readme, re.S)
        self.assertIsNotNone(m, msg="README 里找不到资产池表标记块")
        # 分隔行是 "|--|" 开头，不会被 "| " 筛进来，所以 lines[0] 是表头、
        # lines[1:] 才是数据行。
        lines = [ln for ln in m.group(1).split("\n") if ln.startswith("| ")]
        self.assertTrue(lines and lines[0].startswith("| 代码"),
                        msg="资产池表的表头不见了")
        return lines[1:]

    def test_report_has_the_universe_table(self):
        tbl = self.rep.get("universe_table") or []
        self.assertGreater(len(tbl), 10, msg="report.json 里没有 universe_table")

    def test_readme_rows_match_the_report_row_by_row(self):
        tbl = self.rep.get("universe_table") or []
        rows = self._table_rows()
        self.assertEqual(len(rows), len(tbl),
                         msg="README 资产池表的行数与 report.json 对不上")
        for ln, r in zip(rows, tbl):
            cells = [c.strip() for c in ln.strip("|").split("|")]
            self.assertEqual(cells[0].strip("`"), r["code"], msg=ln)
            self.assertEqual(cells[1], r.get("name", ""), msg=ln)
            self.assertEqual(cells[3], r.get("raw_first") or "—", msg=ln)
            self.assertEqual(cells[4].replace("**", ""),
                             r.get("usable_first") or "—", msg=ln)
            self.assertEqual(cells[5], r.get("note") or "", msg=ln)

    def test_every_asset_in_the_data_quality_table_is_listed(self):
        """数据体检里出现的标的，资产池表里必须一个不少。"""
        tbl = {r["code"] for r in (self.rep.get("universe_table") or [])}
        assets = {a["code"] for a in
                  ((self.rep.get("data_quality") or {}).get("assets") or [])}
        self.assertTrue(assets)
        self.assertFalse(assets - tbl,
                         msg=f"这些标的没进资产池表：{sorted(assets - tbl)}")

    def test_an_early_start_must_be_a_proxy_backfill(self):
        """可用起点早于原始缓存起点，只可能是因为上市前那段由指数代理接上了。

        反过来说：如果没有代理，引擎就不可能知道一个它根本没抓到过的日期 ——
        那种"早于缓存起点"的可疑日期必须被代理这件事解释得通。
        """
        for r in (self.rep.get("universe_table") or []):
            raw, usable = r.get("raw_first"), r.get("usable_first")
            if not raw or not usable or usable >= raw:
                continue
            note = r.get("note") or ""
            self.assertIn("代理", note,
                          msg=f"{r['code']} 的可用起点 {usable} 早于原始缓存 "
                              f"起点 {raw}，但备注里没有代理接上这件事：{note}")

    def test_cleaning_only_trims_from_the_front(self):
        """清洗只会丢掉**前面**那一整段，不会动到结尾。"""
        for r in (self.rep.get("universe_table") or []):
            raw, clean = r.get("raw_first"), r.get("clean_first")
            if not raw or not clean:
                continue
            self.assertGreaterEqual(
                clean, raw,
                msg=f"{r['code']} 的清洗后起点 {clean} 早于原始起点 {raw}")
            self.assertGreaterEqual(
                r.get("usable_last") or "", r.get("usable_first") or "",
                msg=f"{r['code']} 的可用区间首尾颠倒")


class TestOutreachDraftsAreNotStale(unittest.TestCase):
    """投放稿里的数字也必须跟着数据走 —— 抄错的数字发出去就是错的宣传。

    ``docs/REDDIT_HN.md`` 是四份可以整段复制去发帖的草稿。草稿天然是
    手抄的（它得读起来像人写的），但**数字**不该手抄：数据一刷新，
    草稿里的回撤、收益、测试数就变成旧数字 —— 而它是被复制到公开
    论坛上的那一段。

    所以这里把草稿按"必须引用当前数字"来审：数字对不上就红。
    """

    maxDiff = 2000

    @classmethod
    def setUpClass(cls):
        report_path = os.path.join(ROOT, "docs", "report.json")
        if not os.path.exists(report_path):
            raise unittest.SkipTest("还没有生成 docs/report.json")
        with open(report_path, encoding="utf-8") as fh:
            cls.rep = json.load(fh)
        draft_path = os.path.join(ROOT, "docs", "REDDIT_HN.md")
        if not os.path.exists(draft_path):
            raise unittest.SkipTest("还没有 docs/REDDIT_HN.md")
        with open(draft_path, encoding="utf-8") as fh:
            cls.draft = fh.read()
        cls.total, _ = count_tests()

    def _m(self, key):
        return self.rep["windows"]["B"]["strategies"][key]["metrics"]

    def test_draft_quotes_the_current_window_b_numbers(self):
        steve = self._m("steve")
        csi = self._m("csi300")
        spy = self._m("spy")
        expected = [
            f"{steve['maxdd'] * 100:.2f}%",     # -10.14%
            f"{csi['maxdd'] * 100:.2f}%",       # -52.86%
            f"{spy['maxdd'] * 100:.2f}%",       # -47.40%
            f"{steve['cagr'] * 100:.2f}%",      # 4.98%
            f"{spy['cagr'] * 100:.2f}%",        # 10.41%
            f"{(spy['cagr'] - steve['cagr']) * 100:.2f} percentage points",
        ]
        for token in expected:
            self.assertIn(token, self.draft,
                          msg=f"投放稿里没有当前的数字 {token} —— "
                              f"数据刷新后草稿没跟着改")

    def test_draft_quotes_the_current_test_count(self):
        self.assertIn(f"{self.total} regression tests", self.draft,
                      msg=f"投放稿里的测试数不是 {self.total}")
        self.assertIn(f"{self.total} tests", self.draft,
                      msg=f"投放稿里的测试数不是 {self.total}")

    def test_draft_has_no_known_stale_numbers(self):
        """这些是历史上真实出现过的旧数字，留着就说明草稿没更新。"""
        for token in ("-9.96%", "-52.89%", "-47.27%", "4.77% vs 10.56%",
                      "5.7 percentage points", "102 regression tests",
                      "102 tests"):
            self.assertNotIn(token, self.draft,
                             msg=f"投放稿里还留着旧数字 {token}")


class TestStatusSnapshotIsComputed(unittest.TestCase):
    """GROWTH.md 顶部的「当前状态」必须现算，不能手抄。

    那块里写的东西全是**会变的外部事实**：star 数、仓库流量、最新
    Release、五个收录 PR 的状态、还有测试数。手抄的外部事实有个特点：
    它抄完就不动了，于是它同时是过期的记录和看起来像现状的错觉。

    ``scripts/status_snapshot.py`` 把它们变成"跑一次量一遍"。这个测试
    不联网（CI 里也不该联网），但守住两件事：
      1. 渲染逻辑确实是"快照进去、文本出来"，不是常量字符串；
      2. GROWTH.md 里那个测试数就是真实测试数 —— 这一条是本仓库自己的
         事实，不需要网络，所以 CI 可以查。
    """

    maxDiff = 2000

    SNAPSHOT = {
        "repo": "aazh2026/vlab", "star_target": 100,
        "stars": 7, "forks": 2, "watchers": 3,
        "traffic": {"count": 9, "uniques": 5},
        "release": {"tag": "v1.1.1", "published_at": "2026-11-26"},
        "prs": [{"repo": "x/y", "number": 1, "state": "open",
                 "merged": False, "updated_at": "2026-11-26"}],
        "tests": {"count": 182, "ok": True, "detail": "全绿"},
    }

    @classmethod
    def setUpClass(cls):
        import importlib.util
        path = os.path.join(ROOT, "scripts", "status_snapshot.py")
        spec = importlib.util.spec_from_file_location("status_snapshot", path)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        with open(os.path.join(ROOT, "docs", "GROWTH.md"), encoding="utf-8") as fh:
            cls.growth = fh.read()
        cls.total, _ = count_tests()

    def test_growth_has_the_status_block(self):
        self.assertIn(self.mod.START, self.growth,
                      msg="GROWTH.md 里缺少状态块标记")
        self.assertIn(self.mod.END, self.growth,
                      msg="GROWTH.md 里缺少状态块结束标记")

    def test_status_block_test_line_is_well_formed(self):
        """测试那一行必须长得像一行测试数。

        这里**故意不**拿它跟真实测试数比对：那一行本身就是"跑出来的
        结果"，而这个测试又属于被跑的那一次 —— 拿它跟自己比会绕成死
        循环（数字一旧 → 测试红 → 记录成"有失败" → 永远红）。
        真实数字由 CI 的 `status_snapshot.py --local-only --check` 守。
        """
        m = re.search(r"^- 测试：\*\*(\d+) 个\*\*（.+本地实跑(.+)）$",
                      self.growth, re.M)
        self.assertIsNotNone(m,
                             msg="GROWTH.md 的状态块里没有格式对的测试行")
        self.assertGreater(int(m.group(1)), 0)

    def test_render_is_a_function_of_the_snapshot(self):
        out = self.mod.render(dict(self.SNAPSHOT))
        self.assertIn("Star：**7**", out)
        self.assertIn("Release：v1.1.1", out)
        self.assertIn("9 次访问 / 5 uniques", out)
        self.assertIn("182 个", out)
        self.assertIn("OPEN 未合并", out)

    def test_render_does_not_invent_a_missing_traffic_number(self):
        """取不到的数字要如实说取不到 —— 宁可空着也不能编。"""
        snap = dict(self.SNAPSHOT)
        snap["traffic"] = None
        out = self.mod.render(snap)
        self.assertIn("查不到", out)
        self.assertNotIn("次访问", out)

    def test_replace_block_keeps_the_markers(self):
        text = "前言\n%s\n旧内容\n%s\n后记\n" % (self.mod.START, self.mod.END)
        out = self.mod.replace_block(text, "- 新内容")
        self.assertIn(self.mod.START, out)
        self.assertIn(self.mod.END, out)
        self.assertIn("- 新内容", out)
        self.assertNotIn("旧内容", out)

    def test_patch_test_line_touches_nothing_else(self):
        text = ("- Star：**0**\n- 测试：**1 个**（旧的）\n- Release：v1.1.1\n")
        out = self.mod.patch_test_line(
            text, {"count": 42, "ok": True, "detail": "全绿"})
        self.assertIn("- 测试：**42 个**", out)
        self.assertIn("- Star：**0**", out)
        self.assertIn("- Release：v1.1.1", out)
        self.assertNotIn("旧的", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
