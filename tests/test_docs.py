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
    "汇率": "test_fx",
    "来源与语义": "test_provenance",
    "校验与体检": "test_validation",
    "决策契约": "test_decision",
    "账户状态": "test_account",
    "数据": "test_datasource",
    "文档": "test_docs",
    "时间一致性": "test_time_consistency",
    "领域基础": "test_domain_core",
    "财富模型": "test_domain_models",
    "财富引擎": "test_wealth_engine",
    "接口契约": "test_api_v1",
    "持久化": "test_persistence",
    "账本": "test_ledger",
    "导入": "test_imports",
    "行情": "test_market_data",
    "安全": "test_security",
    "性能": "test_performance",
}

BREAKDOWN_RE = re.compile(
    r"（策略 (\d+) \+ 房产 (\d+) \+ 有效性 (\d+) \+ 沙盒 (\d+) "
    r"\+ 前后端对拍 (\d+) \+ 代理 (\d+) \+ 汇率 (\d+) \+ 来源与语义 (\d+) "
    r"\+ 校验与体检 (\d+) \+ 决策契约 (\d+) \+ 账户状态 (\d+) \+ 数据 (\d+) "
    r"\+ 文档 (\d+) "
    r"\+ 时间一致性 (\d+) \+ 领域基础 (\d+) \+ 财富模型 (\d+) \+ 财富引擎 (\d+) "
    r"\+ 接口契约 (\d+) "
    r"\+ 持久化 (\d+) "
    r"\+ 账本 (\d+) \+ 导入 (\d+) \+ 行情 (\d+) \+ 安全 (\d+) \+ 性能 (\d+)）"
)

#: 下列产物是**入库**的，CI 上一定在；但本地第一次 clone 可能还没有。
#: 注意这里用**装饰器**跳过而不是在 setUpClass 里 raise SkipTest：
#: 后者会把整类折叠成 1 个 skip，"Ran N tests" 就会随环境和 Python 版本
#: 漂移（实测 3.9 会少算），README 的徽章也跟着说谎。
_HAS_REPORT = os.path.exists(os.path.join(ROOT, "docs", "report.json"))
_HAS_DRAFT = os.path.exists(os.path.join(ROOT, "docs", "REDDIT_HN.md"))
_HAS_README_EN = os.path.exists(os.path.join(ROOT, "README.en.md"))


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


#: 生成器留下的 HTML 注释标记（读者看不见，但会影响"字面数字"的比对）。
MARKER_RE = re.compile(r"[ \t]*<!--\s*vlab:[a-z0-9-]+(?:=[^>]*)?\s*-->")


def visible(text):
    """去掉生成器留下的标记，返回**读者真正看到**的文本。

    文档里的数字现在是现算的（值后面跟着一个 HTML 注释标记），
    所以"这段文字里有没有 203 个测试"必须先把标记摘掉再找 ——
    否则标记会把数字和后面的词隔开。

    标记连同它前面的空格一起去掉，于是
    "18 <!-- vlab:demo-seconds=18 -->-second tour" 还原成
    "18-second tour"（浏览器里也是这么显示的）。
    """
    return re.sub(r"[ \t]+", " ", MARKER_RE.sub("", text))


def webp_info(path):
    """只用标准库读动图：返回 (时长秒, 帧数, 字节数)。

    动画 WebP 的每个 ANMF 块里都带 3 字节的帧时长，
    全部加起来就是整段动画的时长。
    """
    import struct
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise AssertionError("演示动图不是 WebP")
    off, total_ms, frames = 12, 0, 0
    while off + 8 <= len(data):
        fourcc = data[off:off + 4]
        size = struct.unpack("<I", data[off + 4:off + 8])[0]
        body = data[off + 8:off + 8 + size]
        if fourcc == b"ANMF":
            frames += 1
            total_ms += body[12] | (body[13] << 8) | (body[14] << 16)
        off += 8 + size + (size & 1)
    return total_ms / 1000.0, frames, len(data)


sys.path.insert(0, os.path.join(ROOT, "scripts"))
from sync_readme import kpi_items_count, _count_array_items  # noqa: E402  （与 README 生成器同一个数法）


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

    def test_the_fx_source_claim_matches_the_recorded_source(self):
        """文档里"汇率来自哪里"必须跟**实际记录的来源**一致。

        这一句曾经写死成 "Yahoo `CNY=X`"，而实际抓的一直是 ECB 参考汇率
        （抓取源在 ``datasource.fetch_fx`` 里换过一次，文档没跟着改）。
        写死的来源比不写更糟：读者会照着它去核对，核对不上就以为数据坏了。

        现在那句声明由 ``scripts/sync_readme.py`` 从 ``report.json`` 的
        ``fx.source`` 现算；这个测试守住它别再被手抄回去。
        """
        report_path = os.path.join(ROOT, "docs", "report.json")
        with open(report_path, encoding="utf-8") as fh:
            rep = json.load(fh)
        source = (rep.get("fx") or {}).get("source")
        self.assertIn(source, ("ecb", "yahoo"),
                      msg="报告里没有记录汇率来源（fx.source=%r）" % source)
        n_points = (rep.get("fx") or {}).get("n_points")
        label = {"ecb": "ECB", "yahoo": "Yahoo"}[source]
        other = {"ecb": "Yahoo", "yahoo": "ECB"}[source]
        for rel in ("README.md", "README.en.md"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                text = fh.read()
            rows = [ln for ln in text.split("\n")
                    if "USDCNY" in ln or "USDCNY" in ln]
            self.assertTrue(rows, msg="%s 里找不到那句汇率声明" % rel)
            for ln in rows:
                self.assertIn(label, ln,
                              msg="%s 的汇率声明没有提到真实来源 %s：%s"
                                  % (rel, label, ln))
                self.assertNotIn(other, ln,
                                 msg="%s 的汇率声明写着 %s（真实来源是 %s）：%s"
                                     % (rel, other, label, ln))
                self.assertIn(str(n_points), ln,
                              msg="%s 的汇率声明里的日点数不是 %s：%s"
                                  % (rel, n_points, ln))


@unittest.skipUnless(_HAS_REPORT, "还没有生成 docs/report.json")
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


@unittest.skipUnless(_HAS_REPORT and _HAS_DRAFT,
                     "还没有 docs/report.json 或 docs/REDDIT_HN.md")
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
        with open(report_path, encoding="utf-8") as fh:
            cls.rep = json.load(fh)
        draft_path = os.path.join(ROOT, "docs", "REDDIT_HN.md")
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
        draft = visible(self.draft)
        self.assertIn(f"{self.total} regression tests", draft,
                      msg=f"投放稿里的测试数不是 {self.total}")
        self.assertIn(f"{self.total} tests", draft,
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


@unittest.skipUnless(_HAS_REPORT, "还没有生成 docs/report.json")
class TestInlineNumbersAreComputed(unittest.TestCase):
    """句子**中间**的数字也得现算 —— 块标记管不了它们。

    有些结论写在句子里："面板里 26 条策略曲线"、"窗口 B 有 4781 个交易日"。
    整行变成生成行会把散文也拖进代码，所以 ``scripts/sync_readme.py``
    提供了**内联标记**：只把那个数字换掉，句子留在人手里。

    标记带着上一次生成的值（``<!-- vlab:n-strategies=26 -->``），
    这样下一轮能精确地把旧值抠掉换新的 —— 只留"值 + 标记"的话，
    跑两遍就会变成"26 26 条策略曲线"。
    """

    maxDiff = 2000

    @classmethod
    def setUpClass(cls):
        import importlib.util
        path = os.path.join(ROOT, "scripts", "sync_readme.py")
        spec = importlib.util.spec_from_file_location("sync_readme_mod", path)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        report_path = os.path.join(ROOT, "docs", "report.json")
        with open(report_path, encoding="utf-8") as fh:
            cls.rep = json.load(fh)
        cls.texts = {}
        for rel in cls.mod.PATHS:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                cls.texts[rel] = fh.read()

    def _fake_report(self, n_per_window):
        return {"windows": {"A": {"strategies": {str(i): {} for i in range(n_per_window)}},
                            "B": {"strategies": {str(i): {} for i in range(n_per_window)}}}}

    def test_every_inline_marker_is_actually_used(self):
        """标记没被用上 = 机制死了（或者标记被生成过程吃掉了）。"""
        for rel, table in self.mod.INLINE.items():
            for name in table:
                self.assertIn("<!-- vlab:%s" % name, self.texts[rel],
                              msg=f"{rel} 里没用上内联标记 {name}")

    def test_inline_values_match_the_report(self):
        """标记旁边的可见数字必须等于现算值，也必须等于标记里带的旧值。

        "现算值"分两类：
          * 报告里的数（策略条数、窗口天数）→ 从 report.json 取；
          * 本仓库自己的数（测试数、演示时长、KPI 卡片数）→ **在这里
            独立算一遍**，不去问生成器 —— 否则生成器错了测试也跟着错。
        """
        total, per_file = count_tests()
        zh_parts, en_parts = [], []
        for zh, en, filename in self.mod.TEST_CATEGORIES:
            mod = filename[:-3]
            n = per_file.get(mod, 0)
            zh_parts.append("%s %d" % (zh, n))
            en_parts.append("%s %d" % (en, n))
        breakdown = {
            "README.md": "%d 个测试（%s）" % (total, " + ".join(zh_parts)),
            "docs/POST_zh.md": "%d 个回归测试（%s）" % (total, " + ".join(zh_parts)),
            "README.en.md": "%d tests (%s)" % (total, " + ".join(en_parts)),
        }
        demo = os.path.join(ROOT, ".github", "assets", "demo.webp")
        seconds = round(webp_info(demo)[0]) if os.path.exists(demo) else None
        kpis = kpi_items_count()
        # 行情矩阵的体积：独立再压一次（不问生成器），否则生成器算错测试也跟着错。
        market = os.path.join(ROOT, "docs", "market.js")
        gzip_kb = None
        if os.path.exists(market):
            import gzip
            with open(market, "rb") as fh:
                packed = gzip.compress(fh.read(), 9, mtime=0)
            gzip_kb = str(int(round(len(packed) / 1024.0)))

        expected = {
            "n-strategies": sum(
                len((w or {}).get("strategies") or {})
                for w in (self.rep.get("windows") or {}).values()),
            "win-b-days": (self.rep["windows"]["B"] or {}).get("days"),
            "win-b-span": "%s ~ %s" % (
                str(self.rep["windows"]["B"]["start"])[:7],
                str(self.rep["windows"]["B"]["end"])[:7]),
            "test-count": str(total),
            "demo-seconds": None if seconds is None else str(seconds),
            "kpi-count": str(kpis),
            "market-gzip-kb": gzip_kb,
        }
        for rel, text in self.texts.items():
            for m in re.finditer(r"<!-- vlab:([a-z0-9-]+)=([^>]+) -->", text):
                name, val = m.group(1), m.group(2)
                if name == "test-breakdown":
                    want = breakdown.get(rel)
                    self.assertIsNotNone(
                        want, msg=f"不知道 {rel} 的测试明细该长什么样")
                elif name in expected:
                    want = expected[name]
                    if want is None:
                        continue
                else:
                    continue
                self.assertEqual(val, str(want),
                                 msg=f"{rel} 里 {name} 写着 {val}，"
                                     f"现算是 {want}")
                before = text[:m.start()].rstrip()
                self.assertTrue(before.endswith(val),
                                msg=f"{rel} 里 {name} 的可见数字与标记里的值对不上："
                                    f"…{before[-40:]}")

    def test_inline_replacement_is_idempotent(self):
        """跑两遍结果必须一样 —— 否则文档会自己长出"26 26"。"""
        for rel in self.mod.PATHS:
            once = self.mod._replace_inline(self.texts[rel], rel, self.rep)
            twice = self.mod._replace_inline(once, rel, self.rep)
            self.assertEqual(once, twice, msg=f"{rel} 的内联替换不幂等")
            self.assertEqual(once, self.texts[rel],
                             msg=f"{rel} 的内联数字已经不是现算值")

    def test_inline_replacement_refreshes_a_stale_value(self):
        """值变了要能换掉，而不是在旧值后面再接一个。"""
        text = "面板里 26 <!-- vlab:n-strategies=26 --> 条策略曲线"
        out = self.mod._replace_inline(text, "README.md",
                                       self._fake_report(3))
        self.assertIn("面板里 6 <!-- vlab:n-strategies=6 --> 条策略曲线", out)
        self.assertNotIn("26 6", out)

    def test_unknown_inline_marker_is_left_alone(self):
        """不认识的标记不能被乱改（行标记也走这里，必须原样保留）。"""
        text = "| 年化 6.78% | <!-- vlab:fix-cagr-row -->"
        out = self.mod._replace_inline(text, "README.md", self.rep)
        self.assertEqual(text, out)

    def test_fenced_claims_are_refreshed_by_pattern(self):
        """复制粘贴稿（代码围栏里的正文）里的数字也要能刷新。

        围栏里放不了内联标记（读者会看见，粘出去更难看），
        所以生成器改用**模式替换**：认出句子里的旧数字，换成现算值。
        这个机制必须真的换得掉 —— 否则测试数变了，稿子里还写着旧数，
        而 CI 一声不吭。
        """
        rel = "docs/REDDIT_HN.md"
        total = count_tests()[0]
        stale = self.texts[rel].replace("%d regression tests" % total,
                                        "1 regression tests")
        self.assertNotEqual(stale, self.texts[rel],
                            msg="投放稿里找不到「N regression tests」的说法")
        out = self.mod._replace_claims(stale, rel, self.rep)
        self.assertIn("%d regression tests" % total, out)
        # 注意：必须用"前面不是数字"来判定，否则测试数一旦以 1 结尾
        # （261、271、301……），"261 regression tests" 里就藏着
        # "1 regression tests"，这条断言会**假失败**。
        self.assertNotRegex(out, r"(?<!\d)1 regression tests")

    def test_no_generator_marker_hides_inside_a_code_fence(self):
        """围栏里不能藏着标记 —— 那会让数字悄悄冻在旧值上。

        围栏内写标记有两个坏处：读者看得见；而且生成器一旦把标记丢掉，
        下次就找不到那个数字了，它从此不再刷新（静默的谎）。
        """
        for rel, text in self.texts.items():
            in_fence = False
            for i, line in enumerate(text.split("\n"), 1):
                if line.lstrip().startswith("```"):
                    in_fence = not in_fence
                    continue
                if in_fence and "<!-- vlab:" in line:
                    self.fail("%s 第 %d 行在代码围栏里带了生成标记：%s"
                              % (rel, i, line.strip()[:80]))

    def test_generator_refuses_a_marker_inside_a_code_fence(self):
        """有人往围栏里塞标记 → 生成器必须**报错**，不能默默丢掉。"""
        text = "```\n203 <!-- vlab:test-count=203 --> tests\n```"
        with self.assertRaises(SystemExit):
            self.mod._replace_inline(text, "README.md", self.rep)


class TestParityCountClaimsAgree(unittest.TestCase):
    """文档里"CI 跑 N 项断言"的 N，各处必须一致。

    这里**只**查各处一致，不查 N 是不是真的 —— 真的那条由 CI 的
    ``scripts/check_parity_count.py`` 守（它要跑 node 对拍）。
    实测踩到的坑：本地缓存生成的 fixture 是 5817 条，
    CI 用**已提交的** docs/market.js 生成的是 5813 条，
    文档抄的是前者 —— 差 4 条，文档一直在说 CI 跑一个它没跑的数。
    """

    DOCS = ["README.md", "docs/POST_zh.md", "docs/GROWTH.md",
            "docs/REDDIT_HN.md"]
    CLAIM_RE = re.compile(r"(?P<num>\d[\d,]*)\s*(?P<unit>项断言|assertions|node checks)")

    def test_every_claim_is_the_same_number(self):
        found = []
        for rel in self.DOCS:
            path = os.path.join(ROOT, rel)
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for m in self.CLAIM_RE.finditer(text):
                found.append((rel, int(m.group("num").replace(",", "")), m.group(0)))
        self.assertTrue(found, msg="文档里找不到任何断言条数的说法")
        numbers = {num for _, num, _ in found}
        self.assertEqual(len(numbers), 1,
                         msg=f"文档里的断言条数不止一个：{sorted(numbers)} —— "
                             f"明细：{found}")
        self.assertGreater(numbers.pop(), 0)

    def test_the_claim_is_not_the_stale_local_number(self):
        """5817 是本地缓存那个数（CI 实际跑的是 5813），不许再回来。"""
        for rel in self.DOCS:
            path = os.path.join(ROOT, rel)
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for m in self.CLAIM_RE.finditer(text):
                num = int(m.group("num").replace(",", ""))
                self.assertNotEqual(num, 5817,
                                    msg=f"{rel} 里又写着 5817 —— 那是本地缓存的数，"
                                        f"CI 跑的是 5813（{m.group(0)}）")


class TestDashboardAndDemoClaims(unittest.TestCase):
    """面板与演示素材的"可见事实"也要守住：KPI 卡片数、演示时长、体积。

    README 顶上那行副标题是整个项目最显眼的一句承诺：
    "18 秒看完整面板：双窗口切换 → 8 个 KPI → …"。这三个数字
    （18 秒 / 8 个 KPI / 动图体积）都是**会漂的**：

    * 改一次 KPI 布局，卡片数就变了，副标题还在说 8 个；
    * 重新录一遍演示，时长变了，副标题还在说 18 秒；
    * 重新压一遍 WebP，体积变了，GROWTH.md 还在说 405 KB。

    这里全部**现量**：KPI 卡片数从 React 源码（``KpiRow.jsx``）里数，
    演示时长与体积从动图文件的字节里读。
    """

    maxDiff = 2000

    DEMO = os.path.join(ROOT, ".github", "assets", "demo.webp")

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            cls.readme = fh.read()
        with open(os.path.join(ROOT, "docs", "GROWTH.md"), encoding="utf-8") as fh:
            cls.growth = fh.read()

    def _kpi_count(self):
        return kpi_items_count()

    def _webp(self):
        if not os.path.exists(self.DEMO):
            self.skipTest("没有 .github/assets/demo.webp")
        return webp_info(self.DEMO)

    def test_kpi_card_count_matches_the_readme_claim(self):
        n = self._kpi_count()
        self.assertGreater(n, 0, msg="KPI 卡片数数不出来")
        readme = visible(self.readme)
        for pattern in (r"→ (\d+) 个 KPI →", r"(\d+) KPIs,"):
            m = re.search(pattern, readme)
            self.assertIsNotNone(m, msg=f"README 里找不到 KPI 数量的说法（{pattern}）")
            self.assertEqual(int(m.group(1)), n,
                             msg=f"README 说 {m.group(1)} 个 KPI，"
                                 f"面板里实际是 {n} 个")

    def test_demo_duration_matches_the_readme_claim(self):
        seconds, frames, _size = self._webp()
        self.assertGreater(frames, 0, msg="演示动图里没有帧")
        readme = visible(self.readme)
        for pattern in (r"(\d+) 秒看完整面板", r"(\d+)-second tour"):
            m = re.search(pattern, readme)
            self.assertIsNotNone(m, msg=f"README 里找不到演示时长的说法（{pattern}）")
            self.assertEqual(int(m.group(1)), round(seconds),
                             msg=f"README 说 {m.group(1)} 秒，"
                                 f"动图实际是 {seconds:.3f} 秒")

    def test_demo_size_matches_the_growth_claim(self):
        _seconds, _frames, size = self._webp()
        kb = round(size / 1024)
        m = re.search(r"WebP (\d+) KB", self.growth)
        self.assertIsNotNone(m, msg="GROWTH.md 里找不到动图体积的说法")
        self.assertEqual(int(m.group(1)), kb,
                         msg=f"GROWTH.md 说 {m.group(1)} KB，"
                             f"动图实际是 {size} 字节（{kb} KB）")


class TestTheKpiCounterCountsCardsNotCommas(unittest.TestCase):
    """KPI 卡片数这个数法，自己出过 bug —— 所以它得有守卫。

    2026-12-01 前端迁到 React，KPI 列表变成 ``KpiRow.jsx`` 里的
    ``const items = [...]``。数法从"数以 [ 开头的行"改成"括号配平数顶层元素"，
    改完当天就数出了 **9** 而不是 **8** —— 因为数组最后一个元素后面跟了个
    **尾逗号**，"顶层逗号 + 1"就多算了一张。

    这次事故不影响结论（README 上写的是 8，真实也是 8），但它说明
    **新数法比旧数法更容易骗人**：旧数法一改缩进就失效，新数法一改
    书写风格就失效 —— 而 prettier 随手加的尾逗号，正是"随手"。

    所以这里拿**合成输入**把数法的每条规则钉死。
    """

    def test_a_plain_array_counts_its_elements(self):
        self.assertEqual(_count_array_items("const items = [1, 2, 3];"), 3)

    def test_a_trailing_comma_does_not_add_a_card(self):
        # 真实事故：8 个元素 + 尾逗号，被数成 9 个。
        self.assertEqual(_count_array_items("const items = [1, 2, 3,];"), 3)
        self.assertEqual(_count_array_items("const items = [\n  1,\n  2,\n];"), 2)

    def test_brackets_inside_strings_are_not_brackets(self):
        src = 'const items = [t("a, b", "c)"), t("d", "e"),];'
        self.assertEqual(_count_array_items(src), 2)

    def test_brackets_inside_template_literals_are_not_brackets(self):
        src = ("const items = [\n"
               "  t(`${a ? b(c) : \"\"} 元`, `¥${d(e)}`),\n"
               "  t(\"x\", \"y\"),\n"
               "];")
        self.assertEqual(_count_array_items(src), 2)

    def test_nested_arrays_do_not_add_commas(self):
        self.assertEqual(_count_array_items("const items = [[1, 2], [3, 4]];"), 2)

    def test_the_real_kpi_row_has_a_stable_count(self):
        # 数字本身不是重点，重点是"数法与渲染结果一致"。
        # 真值由 scripts/browser_check.js 的 KPI 断言守住（面板上确实 8 张）。
        self.assertEqual(kpi_items_count(), 8)


@unittest.skipUnless(_HAS_README_EN and _HAS_REPORT,
                     "还没有 README.en.md 或 docs/report.json")
class TestEnglishReadmeIsHonest(unittest.TestCase):
    """英文版 README 不是"翻译完就拉倒"，它得守住同一批承诺。

    * 它必须真的存在（顶部链接不能指向空文件）；
    * 它必须真的是英文 —— 一个汉字都不许有（混排会显得像机翻，
      而且英文读者根本不需要那些汉字）；
    * 免责声明必须在里面（英文读者同样需要"这不是投资建议"）；
    * 两个版本必须互链（有人看不懂英文是常态）；
    * 里面的策略表必须跟 report.json 对得上（跟中文版同一套数字），
      而且用的是英文标签（label_en），不是把中文表格原样搬过去。
    """

    CJK = re.compile("[　-〿㐀-䶿一-鿿豈-﫿＀-￯]")

    @classmethod
    def setUpClass(cls):
        path = os.path.join(ROOT, "README.en.md")
        with open(path, encoding="utf-8") as fh:
            cls.text = fh.read()
        report_path = os.path.join(ROOT, "docs", "report.json")
        with open(report_path, encoding="utf-8") as fh:
            cls.rep = json.load(fh)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            cls.zh = fh.read()

    def _rows(self):
        return [ln for ln in self.text.split("\n")
                if ln.startswith("| ") and "%" in ln and "¥" in ln]

    def test_it_exists_and_is_not_a_stub(self):
        self.assertGreater(len(self.text.split("\n")), 50,
                           msg="README.en.md 太短了 —— 像是没写完")

    def test_it_is_actually_english(self):
        hits = [ln for ln in self.text.split("\n") if self.CJK.search(ln)]
        self.assertEqual(hits, [],
                         msg="英文版里混进了汉字：%s" % hits[:3])

    def test_it_carries_the_disclaimer(self):
        low = self.text.lower()
        for phrase in ("past performance", "investment advice", "risk"):
            self.assertIn(phrase, low,
                          msg=f"英文版缺免责声明里的「{phrase}」")

    def test_both_versions_link_to_each_other(self):
        self.assertIn("README.md", self.text,
                      msg="英文版没有链接回中文版")
        self.assertIn("README.en.md", self.zh,
                      msg="中文版没有指向英文版")

    def test_its_tables_match_the_report(self):
        """英文表里的年化和策略名必须都来自 report.json。"""
        rows = self._rows()
        self.assertGreater(len(rows), 10, msg="英文版的策略表不见了？")
        known_cagr = {round(s["metrics"]["cagr"] * 100.0, 2)
                      for w in self.rep["windows"].values()
                      for s in w["strategies"].values()}
        labels = {s["label_en"] for w in self.rep["windows"].values()
                  for s in w["strategies"].values()}
        for ln in rows:
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if len(cells) < 5:
                continue
            cagr = cells[1].replace("**", "")
            if not cagr.endswith("%"):
                continue
            value = round(float(cagr[:-1]), 2)
            self.assertIn(value, known_cagr,
                          msg=f"英文表里的 {cagr} 不是任何一条策略的年化：{ln}")
            name = cells[0].replace("**", "")
            self.assertIn(name, labels,
                          msg=f"英文表里的策略名「{name}」不是 report.json 的英文标签")

    def test_the_english_wording_is_not_a_copy_of_the_chinese(self):
        """中文标签不许直接混进英文表（那等于没翻译）。"""
        zh_labels = {s["label"] for w in self.rep["windows"].values()
                     for s in w["strategies"].values()}
        for ln in self._rows():
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if len(cells) < 5:
                continue
            name = cells[0].replace("**", "")
            self.assertNotIn(name, zh_labels,
                             msg=f"英文表里出现了中文策略名：{name}")


class TestNoTextGotMojibake(unittest.TestCase):
    """仓库里的文字里不许出现 U+FFFD（``U+FFFD``）。

    实测踩到过：``DISCLAIMER_ZH`` 里"本项目"的"本"被写成了两个
    ``U+FFFD``，于是**每一个**对外表面（面板横幅、report.json、
    DISCLAIMER.txt）都在显示乱码，而 CI 全绿 —— 没有一个测试看得见
    字符是不是坏的。乱码就是这么进来的：一次文本编辑事故。
    """

    #: 要扫的路径（目录会递归，文件直接看）
    SCAN = [
        "README.md",
        "README.en.md",
        "docs",
        "src",
        "scripts",
        "tests",
        ".github/workflows",
    ]
    SUFFIXES = (".py", ".md", ".txt", ".html", ".js", ".json",
                ".yml", ".yaml", ".cfg", ".toml")

    def _files(self):
        for rel in self.SCAN:
            base = os.path.join(ROOT, rel)
            if os.path.isfile(base):
                yield base
                continue
            if not os.path.isdir(base):
                continue
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames
                              if d not in ("__pycache__", "node_modules")]
                for fn in filenames:
                    if fn.endswith(self.SUFFIXES):
                        yield os.path.join(dirpath, fn)

    def test_no_file_contains_the_replacement_character(self):
        bad = []
        for p in self._files():
            try:
                blob = open(p, "rb").read()
            except OSError:
                continue
            n = blob.count(b"\xef\xbf\xbd")
            if n:
                bad.append("%s(%d)" % (os.path.relpath(p, ROOT), n))
        self.assertEqual(
            bad, [],
            msg="这些文件里有 U+FFFD 乱码，得改回正确的字：%s" % ", ".join(bad))

    def test_the_disclaimer_itself_is_clean(self):
        """免责声明是每个对外表面都会显示的那段话，单独再查一遍。"""
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from vlab.report import DISCLAIMER_EN, DISCLAIMER_ZH
        for name, text in (("zh", DISCLAIMER_ZH), ("en", DISCLAIMER_EN)):
            self.assertNotIn("\ufffd", text,
                             msg="免责声明（%s）里有乱码" % name)
        self.assertIn("本项目", DISCLAIMER_ZH,
                      msg="免责声明的第一句被改坏了")


class TestSiteArtifactsComeFromThisCode(unittest.TestCase):
    """已入库的站点产物必须来自当前源码。

    实测踩到过两回：
    * ``docs/report.json`` 的资产池表曾因为签名与调用处不符而被
      ``except`` 吞掉 —— 重建一次表就没了，而已入库的那份还"看着是好的"；
    * ``docs/sandbox.js`` 跑的是没人测过的旧引擎（``parity_check.js``
      跑的是源码，不是入库的那一份）。

    这类问题 CI 本来看不见：CI 没有行情缓存，重建不了站点。
    所以用**指纹**（算报告用的那批源文件的哈希）把"这份产物是哪版
    代码算出来的"钉住。
    """

    @classmethod
    def setUpClass(cls):
        import importlib.util
        path = os.path.join(ROOT, "scripts", "check_site_artifacts.py")
        spec = importlib.util.spec_from_file_location(
            "check_site_artifacts", path)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from vlab import report as R
        cls.report = R

    def test_the_committed_report_says_which_code_built_it(self):
        with open(os.path.join(ROOT, "docs", "report.json"), encoding="utf-8") as fh:
            rep = json.load(fh)
        fp = rep.get("code_fingerprint")
        self.assertIsInstance(fp, str,
                              msg="report.json 里没有 code_fingerprint —— "
                                  "它是旧版构建的")
        self.assertRegex(fp, r"^[0-9a-f]{16}$",
                         msg="code_fingerprint 不是 16 位十六进制")

    def test_the_fingerprint_is_deterministic(self):
        self.assertEqual(self.report.code_fingerprint(),
                         self.report.code_fingerprint())

    def test_the_fingerprint_covers_the_modules_that_decide_the_report(self):
        for name in ("engine.py", "report.py", "metrics.py", "strategies.py",
                     "windows.py", "validate.py", "proxy.py"):
            self.assertIn(name, self.report.FINGERPRINT_MODULES,
                          msg="%s 不在指纹覆盖范围里 —— 改了它却不用重建站点"
                              % name)

    def test_the_checker_catches_a_stale_artifact(self):
        """用临时目录造一份"旧产物"，看检查脚本会不会抓出来。"""
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src", "vlab", "web")
            dst = os.path.join(td, "docs")
            os.makedirs(src)
            os.makedirs(dst)
            with open(os.path.join(src, "sandbox.js"), "w", encoding="utf-8") as fh:
                fh.write("// new engine\n")
            with open(os.path.join(src, "index.html"), "w", encoding="utf-8") as fh:
                fh.write('fetch("api/report")\n')
            # 入库的是**旧**引擎
            with open(os.path.join(dst, "sandbox.js"), "w", encoding="utf-8") as fh:
                fh.write("// old engine\n")
            # 入库的面板还没套用那处改写
            with open(os.path.join(dst, "index.html"), "w", encoding="utf-8") as fh:
                fh.write('fetch("api/report")\n')
            with open(os.path.join(dst, "report.json"), "w", encoding="utf-8") as fh:
                json.dump({"code_fingerprint": "0" * 16}, fh)
            problems = self.mod.run(os.path.join(td, "src"), dst)
            self.assertTrue(problems, msg="检查脚本没抓到旧产物")
            joined = " ".join(problems)
            self.assertIn("sandbox.js", joined)
            self.assertIn("index.html", joined)
            self.assertIn("指纹", joined)


class TestTheSuiteCountDoesNotDrift(unittest.TestCase):
    """测试的**个数**不能随环境、随 Python 版本漂移。

    在 ``setUpClass`` 里 ``raise unittest.SkipTest`` 会把整类折叠成 **1 个**
    skip（CPython 3.9 实测：3 个类、13 个测试只剩 3 个），于是
    "Ran N tests" 在"有行情缓存"和"没缓存"两种环境下不一样 —— README
    徽章里的数字就会在 CI 上说谎（实测 CI 报 200，本地报 213，
    GROWTH.md 的状态块因此永远"过期"，CI 直接红）。

    所以：**要跳过就整类用装饰器跳**（``@unittest.skipUnless``），
    被装饰器跳过的测试仍然计入 "Ran N tests"。这个测试守住这条规矩。
    """

    def test_no_test_class_skips_from_set_up_class(self):
        import ast
        offenders = []
        for fn in sorted(os.listdir(TESTS)):
            if not fn.startswith("test_") or not fn.endswith(".py"):
                continue
            path = os.path.join(TESTS, fn)
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                for item in node.body:
                    if not isinstance(item, ast.FunctionDef):
                        continue
                    if item.name != "setUpClass":
                        continue
                    for sub in ast.walk(item):
                        if not isinstance(sub, ast.Raise):
                            continue
                        exc = sub.exc
                        name = getattr(getattr(exc, "func", None), "attr", "")
                        if name == "SkipTest":
                            offenders.append("%s:%s" % (fn, node.name))
        self.assertEqual(
            offenders, [],
            msg=("这些类在 setUpClass 里 raise SkipTest，会让测试总数随环境"
                 "和 Python 版本漂移（整类折叠成 1 个 skip）。改用类装饰器"
                 " @unittest.skipUnless(...)。\n  " + "\n  ".join(offenders)))


class TestEveryTestFileStandsOnItsOwn(unittest.TestCase):
    """每个测试文件都要能**单独**被导入。

    坑的来源：``unittest discover`` 按**字母序**导入测试模块，于是只要
    有一个排在前面、并且顺手把 ``src/`` 塞进 ``sys.path``，后面的文件就
    都能 ``import vlab``。反过来 —— 排在最前面的那个自己没写 bootstrap，
    它就 import 失败，而**本地永远看不出来**（本地大家都带着
    ``PYTHONPATH=src`` 跑）。

    实测踩过两回：``tests/test_datasource.py``（新加的，字母序最靠前）
    与 ``tests/test_proxy.py``（一直靠 ``test_parity.py`` 顺手救了它）。
    CI 上 ``python3 -m unittest discover -s tests`` 直接
    ``ModuleNotFoundError: No module named 'vlab'``，四个 Python 版本一起红，
    而本地全绿 —— 这正是"本地全绿但 CI 红了"最典型的形状。

    所以每个测试文件都必须自己写上：

        sys.path.insert(0, .../src)

    这个测试就是那句话的执行者。
    """

    def test_each_test_file_imports_without_help(self):
        import glob
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        offenders = []
        for path in sorted(glob.glob(os.path.join(TESTS, "test_*.py"))):
            mod = os.path.basename(path)[:-3]
            proc = subprocess.run(
                [sys.executable, "-c",
                 "import sys; sys.path.insert(0, %r); import %s"
                 % (TESTS, mod)],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=180,
            )
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()
                offenders.append("%s: %s" % (mod, tail[-1] if tail else "?"))
        self.assertEqual(
            offenders, [],
            msg=("这些测试文件单独导入就失败（CI 上 `python3 -m unittest "
                 "discover -s tests` 会直接报错）：\n  " + "\n  ".join(offenders)
                 + "\n  每个测试文件都要自己写 sys.path.insert(0, .../src)，"
                   "不能靠字母序里排在前面的人顺手。"))


class TestTheVersionNumberIsNotDrifting(unittest.TestCase):
    """版本号不能各说各话。

    ``pyproject.toml`` 和 ``src/vlab/__init__.py`` 各写一个版本号。
    它们不一样的时候，装出来的包和 ``vlab --version`` 报的就不是同一个
    版本 —— 用户会以为装错了。

    现在它们**确实**不一样（``1.1.1`` vs ``1.0.0``）：改版本号是**发布**
    动作，要用户点头，所以本轮不动。可是"暂时不一致"不能是口头约定 ——
    它必须**登记在案**，否则半年后没人记得为什么。

    所以这个测试的规则是：**要么一致，要么两个数字都在迁移计划里出现过**。
    一致的那天，这个测试自动放宽成"必须一致"。
    """

    def _versions(self):
        pyproject = os.path.join(ROOT, "pyproject.toml")
        init = os.path.join(ROOT, "src", "vlab", "__init__.py")
        with open(pyproject, encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r'^\s*version\s*=\s*"([^"]+)"', text, re.M)
        self.assertIsNotNone(m, msg="pyproject.toml 里找不到 version 字段")
        with open(init, encoding="utf-8") as fh:
            text = fh.read()
        m2 = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M)
        self.assertIsNotNone(m2, msg="src/vlab/__init__.py 里找不到 __version__")
        return m.group(1), m2.group(1)

    def test_both_version_numbers_look_like_versions(self):
        for version in self._versions():
            self.assertRegex(
                version, r"^\d+\.\d+(\.\d+)?([abc]\d+)?$",
                msg="版本号 %r 不是常见的写法" % version)

    def test_the_two_version_numbers_agree_or_the_drift_is_registered(self):
        from_pyproject, from_init = self._versions()
        if from_pyproject == from_init:
            return
        plan_path = os.path.join(
            ROOT, "docs", "architecture", "MIGRATION_PLAN.md")
        with open(plan_path, encoding="utf-8") as fh:
            plan = fh.read()
        for version in (from_pyproject, from_init):
            self.assertIn(
                version, plan,
                msg=("pyproject.toml 说 %s，__init__.py 说 %s，两者不一致。"
                     "要么把它们改成同一个数（改版本号是发布动作，"
                     "要用户点头），要么把这两个数字都写进迁移计划 §9，"
                     "让不一致有案可查。" % (from_pyproject, from_init)))


class TestEveryRelativeLinkResolves(unittest.TestCase):
    """文档里的相对链接必须指向真实存在的文件。

    **为什么需要这个测试？**

    写文档的时候最容易犯的错：把 `../../domain/DOMAIN_MODEL.md` 这种
    相对路径写进 `docs/architecture/` 下的文件 —— 少写了一级 `..`，
    链接就指向仓库外面，点开是 404。

    实测踩到过：Phase 0 的迁移计划里就有一条这样的死链，
    一直没人发现，直到这一轮把 docs/ 下的链接全扫了一遍。
    死链不会让任何测试变红，但它会让"文档是可核验的"这句话打折。

    所以这里扫全部 `.md`：取每个 ``](target)`` 形式的相对链接，
    拼到文件所在目录上，要求落在一个真实存在的路径上。
    绝对 URL 与 mailto 一律跳过（那是外网，不归本仓库管）。
    """

    SCAN = ["README.md", "README.en.md", "docs"]

    def _files(self):
        for rel in self.SCAN:
            base = os.path.join(ROOT, rel)
            if os.path.isfile(base):
                yield base
                continue
            if not os.path.isdir(base):
                continue
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames
                              if d not in ("__pycache__", "node_modules")]
                for fn in filenames:
                    if fn.endswith(".md"):
                        yield os.path.join(dirpath, fn)

    def test_relative_links_point_at_real_files(self):
        offenders = []
        pattern = re.compile(r"\]\(([^)#\s]+)(#[^)\s]*)?\)")
        for path in self._files():
            base = os.path.dirname(path)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            for m in pattern.finditer(text):
                target = m.group(1)
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                resolved = os.path.normpath(os.path.join(base, target))
                if not os.path.exists(resolved):
                    rel = os.path.relpath(path, ROOT)
                    offenders.append("%s -> %s" % (rel, target))
        self.assertEqual(
            offenders, [],
            msg=("这些相对链接指向不存在的文件（点开是 404）：\n  "
                 + "\n  ".join(sorted(set(offenders)))
                 + "\n  改链接，或者把文件补上。"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
