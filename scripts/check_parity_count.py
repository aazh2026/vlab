#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核对文档里"CI 用 node 对拍跑 N 项断言"这个 N 是不是真的。

为什么要有这个脚本
------------------
文档里那句"CI 用 node 对拍跑 5813 项断言"是一个**计数类数字**。
计数会随数据与用例变：断言条数 = 固定项 + 每个用例的曲线点数 +
每个标的的抽样点数。行情数据一刷新，条数就可能变。

这里实测踩到过一个真实的坑：

* 本地拿 ``data/`` 缓存生成的 fixture → **5817** 条；
* CI 拿**已提交的** ``docs/market.js`` 生成的 fixture → **5813** 条。

文档里写的是本地那个数 —— 也就是说文档一直在说"CI 跑 5817 项断言"，
而 CI 实际只跑 5813 项。差 4 条。**手抄的计数就是这样骗人的**。

所以这里做两件事：

1. 用 **CI 同样的数据源**（``docs/market.js``）重新生成 fixture 再跑一遍，
   量到的就是 CI 真正会跑出来的条数；
2. 把所有文档里"N 项断言 / N assertions / N node checks"都跟它对齐。

用法::

    python3 scripts/check_parity_count.py           # 核对（不一致则退出码 1）
    python3 scripts/check_parity_count.py --write   # 把文档里的数字改成真实条数
    python3 scripts/check_parity_count.py --skip-regen   # 不重新生成 fixture

CI（frontend-parity job）会跑 ``--check``：数据一刷新、条数一变，
文档就会红，而不是继续假装自己跟 CI 一致。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 文档里所有会写"对拍断言条数"的地方
DOCS = [
    "README.md",
    "docs/POST_zh.md",
    "docs/GROWTH.md",
    "docs/REDDIT_HN.md",
]

#: "5813 项断言" / "5813 assertions" / "5813 node checks"
CLAIM_RE = re.compile(r"(?P<num>\d[\d,]*)\s*(?P<unit>项断言|assertions|node checks)")


def regenerate_fixture() -> None:
    """用**已提交的** docs/market.js 重新生成 fixture（与 CI 同源）。"""
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "parity_fixture.py"),
                    "--from-docs"], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL)


def run_parity() -> int:
    """跑一遍 node 对拍，返回真实断言条数。"""
    out = subprocess.run(["node", os.path.join(ROOT, "scripts", "parity_check.js"),
                           "--json"], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        sys.stderr.write(out.stdout)
        sys.stderr.write(out.stderr)
        raise SystemExit("对拍本身失败了 —— 先修对拍，再谈文档数字")
    line = [ln for ln in out.stdout.splitlines() if ln.strip().startswith("{")]
    if not line:
        raise SystemExit("parity_check.js --json 没有输出 JSON")
    data = json.loads(line[-1])
    if not data.get("ok"):
        raise SystemExit("对拍报告了不一致：%s" % data.get("detail"))
    return int(data["checks"])


def claims() -> list:
    """所有文档里出现的断言条数说法。"""
    out = []
    for rel in DOCS:
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            continue
        text = open(path, encoding="utf-8").read()
        for m in CLAIM_RE.finditer(text):
            out.append((rel, int(m.group("num").replace(",", "")), m.group(0)))
    return out


def main(argv: list) -> int:
    write = "--write" in argv
    if "--skip-regen" not in argv:
        regenerate_fixture()
    real = run_parity()
    found = claims()
    if not found:
        print("✗ 文档里已经找不到\"N 项断言\"这个说法了 —— "
              "证据不许悄悄消失，请把真实条数 %d 写回去" % real)
        return 1

    wrong = [(rel, num, raw) for (rel, num, raw) in found if num != real]
    if write:
        for rel in DOCS:
            path = os.path.join(ROOT, rel)
            if not os.path.exists(path):
                continue
            text = open(path, encoding="utf-8").read()
            new = CLAIM_RE.sub(lambda m: "%d %s" % (real, m.group("unit")), text)
            if new != text:
                open(path, "w", encoding="utf-8").write(new)
                print("↻ 已更新 %s 里的断言条数 → %d" % (rel, real))
        return 0

    if wrong:
        print("✗ 文档里的对拍断言条数与真实值对不上（真实 %d 条）：" % real)
        for rel, num, raw in wrong:
            print("  · %s：写着 %d，应为 %d（%s）" % (rel, num, real, raw))
        print("  跑 `python3 scripts/check_parity_count.py --write` 一键改齐。")
        return 1
    print("✓ 文档里的对拍断言条数与真实值一致（%d 条，%d 处）"
          % (real, len(found)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
