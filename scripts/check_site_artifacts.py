#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查**已入库的站点产物**是不是当前源码的产物。

为什么需要这个？
---------------
CI 里没有行情缓存，所以 CI 重建不了站点；于是"代码改了、站点没重建"
这件事在 CI 是**看不见**的：

* ``docs/report.json`` 还是旧结论，但 ``sync_readme.py --check``
  只读这份已入库的 report.json —— 它照样绿；
* ``docs/sandbox.js`` 还是旧引擎，但 ``parity_check.js`` 跑的是
  ``src/vlab/web/sandbox.js``（源码）—— 它也照样绿。

真正上线的是 ``docs/`` 那一份。源码改了却没重建，陌生人打开站点
看到的就还是旧结论、旧引擎，而 CI 全绿。

这个脚本查三件事：

1. ``docs/sandbox.js``  == ``src/vlab/web/sandbox.js``（逐字节）；
2. ``docs/index.html`` == ``src/vlab/web/index.html``（套用 build_site
   的那一处改写：``fetch("api/report"`` → ``fetch("report.json"``）；
3. ``docs/report.json`` 里的 ``code_fingerprint`` == 当前源码的指纹。

第 3 条靠的是：``build_report`` 把它算报告用的那批源文件的哈希写进
报告里。改了那些文件却不重建，指纹就对不上 —— 而且重建一次就好。

用法::

    python3 scripts/check_site_artifacts.py

退出码 0 = 全部一致；1 = 有不一致（并逐条说明怎么修）。
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
DOCS = os.path.join(ROOT, "docs")
sys.path.insert(0, SRC)

#: build_site.py 对面板 HTML 做的**那一处**改写。
#: Pages 上没有后端，所以面板不能 fetch("api/report")。
INDEX_REWRITES = (('fetch("api/report"', 'fetch("report.json"'),)


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def expected_index_html(src_path: str) -> bytes:
    """按 build_site 的规则生成"应该入库的"面板 HTML。"""
    raw = _read(src_path).decode("utf-8")
    for old, new in INDEX_REWRITES:
        raw = raw.replace(old, new)
    return raw.encode("utf-8")


def check_sandbox(src_path: str, dst_path: str) -> list:
    if not os.path.exists(dst_path):
        return ["%s 不存在 —— 跑 python3 scripts/build_site.py"
                % os.path.relpath(dst_path, ROOT)]
    if _read(src_path) != _read(dst_path):
        return ["%s 与 %s 不一致 —— 线上跑的是没人测过的旧引擎。"
                "跑 python3 scripts/build_site.py"
                % (os.path.relpath(dst_path, ROOT),
                   os.path.relpath(src_path, ROOT))]
    return []


def check_index(src_path: str, dst_path: str) -> list:
    if not os.path.exists(dst_path):
        return ["%s 不存在 —— 跑 python3 scripts/build_site.py"
                % os.path.relpath(dst_path, ROOT)]
    if _read(dst_path) != expected_index_html(src_path):
        return ["%s 与 %s 不一致 —— 跑 python3 scripts/build_site.py"
                % (os.path.relpath(dst_path, ROOT),
                   os.path.relpath(src_path, ROOT))]
    return []


def check_fingerprint(report_path: str, now: str) -> list:
    if not os.path.exists(report_path):
        return ["%s 不存在 —— 跑 python3 scripts/build_site.py"
                % os.path.relpath(report_path, ROOT)]
    try:
        rep = json.loads(_read(report_path).decode("utf-8"))
    except ValueError as exc:
        return ["%s 解析失败：%s" % (os.path.relpath(report_path, ROOT), exc)]
    stored = rep.get("code_fingerprint")
    if not stored:
        return ["%s 里没有 code_fingerprint —— 它是旧版构建的，"
                "跑 python3 scripts/build_site.py 重建"
                % os.path.relpath(report_path, ROOT)]
    if stored != now:
        return ["%s 是旧代码算出来的（指纹 %s ≠ 当前 %s）—— "
                "跑 python3 scripts/build_site.py 重建后一起提交"
                % (os.path.relpath(report_path, ROOT), stored, now)]
    return []


def run(src_dir: str = SRC, docs_dir: str = DOCS) -> list:
    """返回问题列表（空 = 全部一致）。路径可传，便于单测用临时目录。"""
    from vlab.report import code_fingerprint
    problems = []
    problems += check_sandbox(
        os.path.join(src_dir, "vlab", "web", "sandbox.js"),
        os.path.join(docs_dir, "sandbox.js"))
    problems += check_index(
        os.path.join(src_dir, "vlab", "web", "index.html"),
        os.path.join(docs_dir, "index.html"))
    problems += check_fingerprint(
        os.path.join(docs_dir, "report.json"), code_fingerprint())
    return problems


def main() -> int:
    problems = run()
    if problems:
        print("✗ 站点产物不是当前源码的产物：")
        for p in problems:
            print("   -", p)
        return 1
    print("✓ 站点产物与当前源码一致（sandbox.js / index.html / report.json 指纹）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
