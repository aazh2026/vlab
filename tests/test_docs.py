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
import os
import re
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
    "文档": "test_docs",
}

BREAKDOWN_RE = re.compile(
    r"（策略 (\d+) \+ 房产 (\d+) \+ 有效性 (\d+) \+ 沙盒 (\d+) "
    r"\+ 前后端对拍 (\d+) \+ 文档 (\d+)）"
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
