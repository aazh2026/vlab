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


if __name__ == "__main__":
    unittest.main(verbosity=2)
