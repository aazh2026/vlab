#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验已提交的 GitHub Pages 产物是否完整一致 / Verify committed site artifacts.

CI 里不联网重新构建（行情数据是本地缓存，体积大且可复现），
而是校验已提交的 ``docs/`` 产物是否自洽：

* ``index.html`` 存在，且引用的是相对路径 ``report.json``
* ``report.json`` 能解析，且包含两个回测窗口与免责声明
* 面板需要的 DOM 挂载点都在
* ``DISCLAIMER.txt`` 非空
* **纯前端沙盒的两件套（``market.js`` + ``sandbox.js``）都在**，
  且 ``index.html`` 引用了它们 —— 否则 GitHub Pages 上的沙盒是死的

最后一条是本项目踩过的坑：静态站上的沙盒走 ``fetch("api/sandbox")``，
Pages 没有后端，陌生人点「跑回测」只会看到报错。

用法::

    python3 scripts/verify_site.py
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "docs")

REQUIRED_IDS = ["app"]

#: 纯前端沙盒必须随站点发布的两件套
FRONTEND_SANDBOX_FILES = ["market.js", "sandbox.js"]


def fail(msg: str) -> None:
    print("✗ " + msg)
    sys.exit(1)


def main() -> int:
    idx = os.path.join(SITE, "index.html")
    rep = os.path.join(SITE, "report.json")
    dis = os.path.join(SITE, "DISCLAIMER.txt")

    for p in (idx, rep, dis):
        if not os.path.exists(p):
            fail("缺少文件: " + os.path.relpath(p, ROOT))

    html = open(idx, encoding="utf-8").read()
    if 'fetch("report.json"' not in html:
        fail("index.html 未使用相对路径读取 report.json（Pages 上会 404）")
    for i in REQUIRED_IDS:
        if f'id="{i}"' not in html:
            fail(f"index.html 缺少挂载点 id={i}")
    if "cdn." in html or "https://unpkg" in html or "cdnjs" in html:
        fail("index.html 引用了外部 CDN —— 必须保证离线可打开")

    data = json.load(open(rep, encoding="utf-8"))
    for w in ("A", "B"):
        if w not in data.get("windows", {}):
            fail(f"report.json 缺少窗口 {w}")
    for s in ("disclaimer_zh", "disclaimer_en"):
        if not data.get(s):
            fail(f"report.json 缺少 {s}")
    for w in data["windows"].values():
        if not w.get("strategies"):
            fail("窗口 " + w.get("label", "?") + " 没有策略结果")

    d = open(dis, encoding="utf-8").read().strip()
    if len(d) < 50:
        fail("DISCLAIMER.txt 内容过短")

    # ---- 纯前端沙盒（GitHub Pages 上沙盒能跑的唯一原因）----
    for name in FRONTEND_SANDBOX_FILES:
        p = os.path.join(SITE, name)
        if not os.path.exists(p):
            fail("缺少 " + name + " —— 静态站上的沙盒没有它就是死的")
        if os.path.getsize(p) < 1000:
            fail(name + " 体积异常小，可能是空文件")

    for name in FRONTEND_SANDBOX_FILES:
        if f'src="{name}"' not in html:
            fail(f"index.html 没有引用 {name} —— 沙盒无法加载")

    # 离线兜底：双击 docs/index.html（file://）时 fetch 会被同源策略拦掉，
    # 必须能退回 data.js 里的 window.VLAB_REPORT。
    # README 与社交卡片都承诺了"可离线运行"，没有它这句话就是假的。
    if "loadOfflineReport" not in html:
        fail("index.html 缺少离线兜底 loadOfflineReport —— 双击打开会显示"
             "「无法加载报告」")
    if "window.VLAB_REPORT" not in html:
        fail("index.html 的兜底没有读取 window.VLAB_REPORT")
    djs = os.path.join(SITE, "data.js")
    if not os.path.exists(djs):
        fail("缺少 data.js —— 离线打开时没有数据可退回")
    else:
        head = open(djs, encoding="utf-8").read(200)
        if "window.VLAB_REPORT" not in head:
            fail("data.js 没有注入 window.VLAB_REPORT")

    # market.js 必须是合法的 JS 包装：window.VLAB_MARKET = {...};
    mjs = open(os.path.join(SITE, "market.js"), encoding="utf-8").read()
    if "window.VLAB_MARKET" not in mjs:
        fail("market.js 没有注入 window.VLAB_MARKET")
    if not mjs.rstrip().endswith(";"):
        fail("market.js 结尾缺少分号（JS 语法错误会让整个脚本不执行）")

    sjs = open(os.path.join(SITE, "sandbox.js"), encoding="utf-8").read()
    if "VLAB_SANDBOX" not in sjs:
        fail("sandbox.js 没有导出 VLAB_SANDBOX")

    # 解析 market.js，验证结构自洽（稀疏下标必须在范围内）
    try:
        payload = json.loads(mjs[mjs.index("{"):mjs.rindex("}") + 1])
    except (ValueError, IndexError) as exc:
        fail("market.js 不是合法的 JSON 包装: " + str(exc))
    n_dates = len(payload.get("dates", []))
    if n_dates < 1000:
        fail("market.js 的交易日轴过短: " + str(n_dates))
    for code, a in payload.get("assets", {}).items():
        if len(a.get("i", [])) != len(a.get("p", [])):
            fail("market.js 资产 " + code + " 的下标与价格长度不一致")
        if any(i < 0 or i >= n_dates for i in a.get("i", [])):
            fail("market.js 资产 " + code + " 的下标越界")

    n = sum(len(w["strategies"]) for w in data["windows"].values())
    print(f"✓ 站点产物校验通过：{n} 条策略曲线，双窗口，免责声明完整，零 CDN")
    print(f"✓ 纯前端沙盒就绪：market.js（{n_dates} 个交易日）"
          f"+ sandbox.js，index.html 已引用")
    print("✓ 离线兜底就绪：file:// 打开时退回 data.js（window.VLAB_REPORT）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
