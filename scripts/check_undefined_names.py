# -*- coding: utf-8 -*-
"""静态检查：有没有**从来没被绑定过**的名字被读取了。

为什么要有这个
--------------
``datasource.yahoo_fx`` 里有一行 ``for t, c in zip(ts, closes):``，
而 ``ts`` / ``closes`` **从来没被定义过** —— 于是这个兜底汇率源每次运行
都抛 NameError，被上层吞成"抓取失败"，汇率悄悄消失，而报告里还写着
"美元资产已折算成人民币"。

这个 bug 躲过了所有测试（那一层根本没有测试），也躲过了运行时的检查
（异常被 catch 掉了）。它只会在**真正需要这个兜底的那一天**发作。

本脚本用 AST 做一次作用域分析，把这类问题在提交前就揪出来。
不依赖任何第三方包（项目的 Python 侧零第三方运行时依赖，CI 也不装包）。

它**只报**一件事
----------------
* "这个名字在任何作用域里都没有被绑定过"。

它**不报**（有意不管，免得变成噪音）：

* 绑定**太晚**（先用了、后才定义）—— Python 会 NameError，但那是另一类问题；
* 类型错误、属性错误；
* ``exec`` / ``eval`` 动态注入的名字、``import *`` 带进来的名字。

用法::

    python3 scripts/check_undefined_names.py            # 查 src/vlab 与 scripts
    python3 scripts/check_undefined_names.py --self-test
    python3 scripts/check_undefined_names.py path/to/file.py
"""
from __future__ import annotations

import ast
import builtins
import os
import sys
from typing import List, Set, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 默认扫描的路径（相对仓库根）。
DEFAULT_TARGETS = [
    os.path.join("src", "vlab"),
    os.path.join("scripts"),
]

BUILTINS = set(dir(builtins))

#: 模块级就有的 dunder（`__file__` 之类）。
MODULE_DUNDERS = {"__file__", "__name__", "__doc__", "__package__",
                  "__spec__", "__builtins__", "__loader__", "__class__"}


class Scope:
    """一条作用域链上的一个节点。"""

    def __init__(self, kind: str, parent: "Scope" = None):
        self.kind = kind                  # module | function | class | comp
        self.names: Set[str] = set()
        self.globals: Set[str] = set()
        self.parent = parent

    def lookup(self, name: str) -> bool:
        s: "Scope" = self
        while s is not None:
            if name in s.names or name in s.globals:
                return True
            s = s.parent
        return False


def _bind_target(node, scope: Scope) -> None:
    """把一个绑定目标（Name / Tuple / Starred）里的名字记进作用域。"""
    if isinstance(node, ast.Name):
        scope.names.add(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for e in node.elts:
            _bind_target(e, scope)
    elif isinstance(node, ast.Starred):
        _bind_target(node.value, scope)


def _bind_pattern(node, scope: Scope) -> None:
    """``match`` 语句的模式也会绑定名字（Python 3.10+）。"""
    if isinstance(node, ast.MatchAs):
        if node.name:
            scope.names.add(node.name)
    elif isinstance(node, ast.MatchStar):
        if node.name:
            scope.names.add(node.name)
    elif isinstance(node, ast.MatchMapping):
        for k in node.keys:
            _bind_pattern(k, scope)
        if node.rest:
            scope.names.add(node.rest)
    elif isinstance(node, (ast.MatchSequence, ast.MatchOr)):
        for p in node.patterns:
            _bind_pattern(p, scope)


def _collect_bindings(body, scope: Scope) -> None:
    """把语句里绑定过的名字都记进 `scope`（不下钻到嵌套作用域）。"""
    for node in body:
        for n in ast.walk(node):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scope.names.add(n.name)
            elif isinstance(n, ast.ClassDef):
                scope.names.add(n.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    scope.names.add((a.asname or a.name).split(".")[0])
            elif isinstance(n, ast.ImportFrom):
                for a in n.names:
                    scope.names.add(a.asname or a.name)
            elif isinstance(n, ast.Assign):
                for t in n.targets:
                    _bind_target(t, scope)
            elif isinstance(n, (ast.AnnAssign, ast.AugAssign)):
                _bind_target(n.target, scope)
            elif isinstance(n, ast.NamedExpr):
                _bind_target(n.target, scope)
            elif isinstance(n, (ast.For, ast.AsyncFor)):
                _bind_target(n.target, scope)
            elif isinstance(n, ast.withitem):
                if n.optional_vars is not None:
                    _bind_target(n.optional_vars, scope)
            elif isinstance(n, ast.ExceptHandler):
                if n.name:
                    scope.names.add(n.name)
            elif isinstance(n, ast.Global):
                scope.globals.update(n.names)
            elif isinstance(n, ast.Lambda):
                for a in ast.walk(n.args):
                    if isinstance(a, ast.arg):
                        scope.names.add(a.arg)
            elif hasattr(ast, "Match") and isinstance(n, ast.Match):
                for c in n.cases:
                    _bind_pattern(c.pattern, scope)


def _bind_args(args, scope: Scope) -> None:
    for arg in list(getattr(args, "posonlyargs", [])) + list(args.args) \
            + list(args.kwonlyargs):
        scope.names.add(arg.arg)
    if args.vararg:
        scope.names.add(args.vararg.arg)
    if args.kwarg:
        scope.names.add(args.kwarg.arg)


class _Checker(ast.NodeVisitor):
    def __init__(self, path: str):
        self.path = path
        self.problems: List[str] = []

    # -- 作用域切换 ------------------------------------------------------
    def visit_FunctionDef(self, node):  # noqa: N802 (ast 的命名)
        new = Scope("function", self.scope)
        _collect_bindings([node], new)
        _bind_args(node.args, new)
        if self.scope.kind == "class":
            new.names.update({"self", "cls"})
        # 默认值与装饰器在**外层**作用域求值
        for d in list(node.args.defaults) + [x for x in node.args.kw_defaults if x]:
            self.visit(d)
        for d in node.decorator_list:
            self.visit(d)
        prev = self.scope
        self.scope = new
        for st in node.body:
            self.visit(st)
        self.scope = prev

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):  # noqa: N802
        new = Scope("function", self.scope)
        _bind_args(node.args, new)
        prev = self.scope
        self.scope = new
        self.visit(node.body)
        self.scope = prev

    def visit_ClassDef(self, node):  # noqa: N802
        new = Scope("class", self.scope)
        _collect_bindings([node], new)
        for d in node.decorator_list:
            self.visit(d)
        for b in node.bases:
            self.visit(b)
        prev = self.scope
        self.scope = new
        for st in node.body:
            self.visit(st)
        self.scope = prev

    def _visit_comp(self, node):
        new = Scope("comp", self.scope)
        for g in node.generators:
            _bind_target(g.target, new)
        # 第一个可迭代对象在**外层**作用域求值，后面的在推导式作用域里
        for i, g in enumerate(node.generators):
            if i == 0:
                self.visit(g.iter)
        prev = self.scope
        self.scope = new
        for i, g in enumerate(node.generators):
            if i > 0:
                self.visit(g.iter)
            for cond in g.ifs:
                self.visit(cond)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.scope = prev

    visit_ListComp = _visit_comp
    visit_SetComp = _visit_comp
    visit_GeneratorExp = _visit_comp
    visit_DictComp = _visit_comp

    # -- 名字读取 --------------------------------------------------------
    def visit_Name(self, node):  # noqa: N802
        if isinstance(node.ctx, ast.Load):
            name = node.id
            if name not in BUILTINS and not self.scope.lookup(name):
                self.problems.append(
                    "%s:%d: undefined name %r" % (self.path, node.lineno, name))


def check_source(src: str, path: str) -> List[str]:
    tree = ast.parse(src, path)
    mod = Scope("module")
    _collect_bindings(tree.body, mod)
    mod.names.update(MODULE_DUNDERS)
    checker = _Checker(path)
    checker.scope = mod
    checker.visit(tree)
    return checker.problems


def check_file(path: str) -> List[str]:
    with open(path, "r", encoding="utf-8") as f:
        return check_source(f.read(), path)


def _py_files(target: str) -> List[str]:
    if os.path.isfile(target):
        return [target]
    out = []
    for root, _dirs, files in os.walk(target):
        if "__pycache__" in root or "/build/" in root.replace(os.sep, "/"):
            continue
        for name in sorted(files):
            if name.endswith(".py"):
                out.append(os.path.join(root, name))
    return out


def self_test() -> int:
    """先证明这个检查器**自己**抓得到东西 —— 不然它只是一段装饰。"""
    bad = "def f():\n    return ts + closes\n"
    problems = check_source(bad, "<self-test>")
    if len(problems) != 2:
        print("✗ 自检失败：应该报出 2 个未定义的名字，实际报了 %d 个：%s"
              % (len(problems), problems))
        return 1
    good = ("import os\n"
            "def f(rows):\n"
            "    ts = [r[0] for r in rows]\n"
            "    closes = [r[1] for r in rows]\n"
            "    return list(zip(ts, closes))\n"
            "class C:\n"
            "    def m(self):\n"
            "        return os.sep\n")
    if check_source(good, "<self-test>"):
        print("✗ 自检失败：干净的代码被误报了：%s" % check_source(good, "<self-test>"))
        return 1
    print("✓ 自检通过：能抓到未定义的名字，也不误报干净的代码")
    return 0


def main(argv: List[str]) -> int:
    args = list(argv)
    if "--self-test" in args:
        rc = self_test()
        if rc:
            return rc
        args.remove("--self-test")
        if not args:
            return 0
    targets = args or DEFAULT_TARGETS
    problems: List[str] = []
    files: List[str] = []
    for t in targets:
        path = t if os.path.isabs(t) else os.path.join(ROOT, t)
        files.extend(_py_files(path))
    for f in sorted(set(files)):
        try:
            problems.extend(check_file(f))
        except SyntaxError as e:
            problems.append("%s: 语法错误：%s" % (f, e))
    if problems:
        print("✗ 发现 %d 处未定义的名字：" % len(problems))
        for p in problems:
            print("   " + p)
        return 1
    print("✓ 没有未定义的名字（扫了 %d 个文件）" % len(set(files)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
