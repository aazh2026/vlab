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

这个脚本查五件事：

1. ``docs/sandbox.js``  == ``src/vlab/web/sandbox.js``（逐字节）；
2. ``docs/app.js`` / ``docs/app.css`` == ``src/vlab/web/`` 下的构建产物；
3. ``docs/index.html`` == ``src/vlab/web/index.html`` == ``webapp/src/index.html``
   （壳页没有构建期改写，三份必须逐字节相同）；
4. **前端指纹**：bundle 里嵌的 ``window.VLAB_BUILD.src_hash`` ==
   当前 ``webapp/src/**`` 的 sha256 —— 这条专门防「改了 React 源码却
   没重新打包」。**不需要 node**：指纹是编进 bundle 的；
5. ``docs/report.json`` 里的 ``code_fingerprint`` == 当前源码的指纹。

第 4 条是 Phase 6 之后新增的。以前前端是一个手写的单文件 HTML，
改了就等于改了产物，不存在"源码与产物不同源"；现在前端是 React 源码
+ 构建产物，就有了这个新的一类漂移。

第 5 条靠的是：``build_report`` 把它算报告用的那批源文件的哈希写进
报告里。改了那些文件却不重建，指纹就对不上 —— 而且重建一次就好。

用法::

    python3 scripts/check_site_artifacts.py

退出码 0 = 全部一致；1 = 有不一致（并逐条说明怎么修）。
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
DOCS = os.path.join(ROOT, "docs")
WEBAPP = os.path.join(ROOT, "webapp")
sys.path.insert(0, SRC)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from build_site import webapp_src_hash  # noqa: E402

#: bundle 里嵌的构建指纹（由 webapp/build.mjs 的 define 注入）
SRC_HASH_RE = re.compile(r'src_hash\s*:\s*"([0-9a-f]{64})"')


def _read(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def check_same(src_path: str, dst_path: str, what: str) -> list:
    """两个文件必须逐字节相同。"""
    if not os.path.exists(dst_path):
        return ["%s 不存在 —— 跑 python3 scripts/build_site.py"
                % os.path.relpath(dst_path, ROOT)]
    if not os.path.exists(src_path):
        return ["%s 不存在" % os.path.relpath(src_path, ROOT)]
    if _read(src_path) != _read(dst_path):
        return ["%s 与 %s 不一致 —— %s。跑 python3 scripts/build_site.py"
                % (os.path.relpath(dst_path, ROOT),
                   os.path.relpath(src_path, ROOT), what)]
    return []


def check_sandbox(src_path: str, dst_path: str) -> list:
    return check_same(src_path, dst_path, "线上跑的是没人测过的旧引擎")


def check_index(src_path: str, dst_path: str) -> list:
    return check_same(src_path, dst_path, "线上跑的是旧壳页")


def check_frontend_hash(bundle_path: str, build_info_path: str,
                        want: str) -> list:
    """bundle 与 BUILD_INFO 里的指纹都必须等于当前源码的指纹。"""
    problems: list = []
    if not os.path.exists(bundle_path):
        return ["%s 不存在 —— 跑 cd webapp && npm run build"
                % os.path.relpath(bundle_path, ROOT)]
    m = SRC_HASH_RE.search(_read(bundle_path).decode("utf-8", "replace"))
    if not m:
        return ["%s 里找不到构建指纹 src_hash —— 它不是当前构建脚本编出来的"
                % os.path.relpath(bundle_path, ROOT)]
    if m.group(1) != want:
        problems.append(
            "%s 的构建指纹 %s ≠ 当前源码 %s —— 改了 webapp/src/** 但没重新打包。"
            "跑 cd webapp && npm run build"
            % (os.path.relpath(bundle_path, ROOT), m.group(1), want))
    if os.path.exists(build_info_path):
        with open(build_info_path, encoding="utf-8") as f:
            info = json.load(f)
        if info.get("src_hash") != want:
            problems.append(
                "%s 的 src_hash %s ≠ 当前源码 %s —— 跑 cd webapp && npm run build"
                % (os.path.relpath(build_info_path, ROOT),
                   info.get("src_hash") or "?", want))
    else:
        problems.append("%s 不存在 —— 跑 cd webapp && npm run build"
                        % os.path.relpath(build_info_path, ROOT))
    return problems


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


def run(src_dir: str = SRC, docs_dir: str = DOCS,
        webapp_dir: str = WEBAPP) -> list:
    """返回问题列表（空 = 全部一致）。路径可传，便于单测用临时目录。"""
    from vlab.report import code_fingerprint
    problems = []
    web = os.path.join(src_dir, "vlab", "web")
    problems += check_sandbox(os.path.join(web, "sandbox.js"),
                              os.path.join(docs_dir, "sandbox.js"))
    problems += check_index(os.path.join(web, "index.html"),
                            os.path.join(docs_dir, "index.html"))
    problems += check_same(os.path.join(web, "index.html"),
                           os.path.join(webapp_dir, "src", "index.html"),
                           "壳页源码与构建产物不同源")
    problems += check_same(os.path.join(web, "app.js"),
                           os.path.join(docs_dir, "app.js"),
                           "线上跑的是旧 bundle")
    problems += check_same(os.path.join(web, "app.css"),
                           os.path.join(docs_dir, "app.css"),
                           "线上跑的是旧样式")
    problems += check_frontend_hash(
        os.path.join(docs_dir, "app.js"),
        os.path.join(web, "BUILD_INFO.json"),
        webapp_src_hash())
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
    print("✓ 站点产物与当前源码一致"
          "（sandbox.js / index.html / app.js / app.css / 前端指纹 / report.json 指纹）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
