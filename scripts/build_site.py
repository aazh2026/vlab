#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建 GitHub Pages 静态站 / Build the static site for GitHub Pages.

产出 ``site/`` 目录，内容包括：

* ``index.html``  —— 交互式面板（零 CDN，单文件，可离线打开）
* ``report.json`` —— 回测报告数据
* ``data.js``     —— 报告数据的 JS 包装（供无服务器环境直接读取）
* ``market.js``   —— 行情矩阵（供**纯前端**沙盒离线回测，无需后端）

``market.js`` 的意义
------------------
GitHub Pages 是纯静态站，没有后端。沙盒若依赖 ``fetch("api/sandbox")``
在 Pages 上必然 404 —— 陌生人点开就看到一个报错面板。
因此把**处理后的行情矩阵**随站点一起发布，由 ``src/vlab/web/sandbox.js``
在浏览器里直接跑回测。

关键约束：导出的价格必须与 Python 引擎**逐位一致**，否则前后端口径
会漂移。由 ``scripts/parity_check.js`` 用 node 对拍锁死这一致性
（见 ``tests/test_parity.py``）。

用法::

    python3 scripts/build_site.py

不需要网络 —— 使用本地已缓存的行情数据。若没有缓存数据，
脚本会尝试在线抓取（``python3 -m vlab fetch``）。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from typing import Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
DATA_DIR = os.path.join(ROOT, "data")
RESULTS_DIR = os.path.join(ROOT, "results")
SITE_DIR = os.path.join(ROOT, "site")
#: GitHub Pages 实际发布的目录（仓库 Settings → Pages → Source: main /docs）
DOCS_DIR = os.path.join(ROOT, "docs")
WEB_DIR = os.path.join(SRC, "vlab", "web")

sys.path.insert(0, SRC)


def _market_payload(series: Dict[str, List[tuple]]) -> Dict:
    """把处理后的行情序列打包成前端可用的最小结构。

    结构::

        {
          "dates":  ["2019-01-18", ...],      # 统一交易日轴（窗口 A）
          "assets": {                         # 稀疏：只存有报价的那几天
            "sh510300": {"i": [0, 1, ...],   # 在 dates 上的下标
                         "p": [3.97, ...]},  # 对应收盘价
          },
          "meta": {...}
        }

    为什么用"稀疏下标"而不是每天一个价格
    --------------------------------------
    跨市场休市日会让大量格子为空。稀疏存储把体积压到约 1/3，
    同时 **:index.html 的 align 逻辑与 Python 端完全等价**
    （见 ``sandbox.js`` 的 ``alignSparse``）。
    """
    # 统一交易日轴：所有资产日期的并集（与 engine.trading_dates 一致）
    all_dates = sorted({d for rows in series.values() for d, _ in rows})
    idx_of = {d: i for i, d in enumerate(all_dates)}

    assets: Dict[str, Dict[str, List]] = {}
    for code, rows in series.items():
        ii: List[int] = []
        pp: List[float] = []
        for d, px in rows:
            ii.append(idx_of[d])
            pp.append(px)
        assets[code] = {"i": ii, "p": pp}

    return {
        "dates": all_dates,
        "assets": assets,
        "meta": {
            "generated_at": None,   # 由调用方填
            "note": "Processed price matrix (money-market synthesis, dividend "
                    "approx, USD->CNY FX applied) — identical to the Python "
                    "engine's input.",
        },
    }


def build() -> int:
    from vlab.engine import load_series
    from vlab.report import build_report, save

    if not os.path.isdir(DATA_DIR) or not os.listdir(DATA_DIR):
        print("! 没有本地行情数据，正在尝试在线抓取…")
        try:
            from vlab.cli import cmd_fetch
            import argparse
            cmd_fetch(argparse.Namespace(codes=[], force=False))
        except Exception as e:
            print("! 抓取失败：", e)
            print("! 请先运行：PYTHONPATH=src python3 -m vlab fetch")
            return 1

    fx_status = {}
    series = load_series(data_dir=DATA_DIR, fx_status=fx_status)
    if not series:
        print("! 无可用数据，无法构建站点")
        return 1

    # 时点口径的同一批行情：用来在报告里量出「长窗口有多少来自后见之明」
    pit_series = load_series(data_dir=DATA_DIR, semantics="point_in_time")

    rep = build_report(series, fx_status=fx_status, pit_series=pit_series)
    save(rep, os.path.join(RESULTS_DIR, "report.json"))

    if os.path.isdir(SITE_DIR):
        shutil.rmtree(SITE_DIR)
    os.makedirs(SITE_DIR)

    # 1) 面板 HTML：改成读取同目录的 report.json（相对路径，Pages 可直接用）
    with open(os.path.join(WEB_DIR, "index.html"), encoding="utf-8") as f:
        html = f.read()
    html = html.replace('fetch("api/report"', 'fetch("report.json"')
    html = html.replace('fetch("api/rebuild"', 'fetch("api/rebuild"')
    with open(os.path.join(SITE_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)

    # 2) 报告 JSON
    shutil.copy(os.path.join(RESULTS_DIR, "report.json"),
                os.path.join(SITE_DIR, "report.json"))

    # 3) JS 包装（便于在控制台或 notebook 里直接引用）
    with open(os.path.join(SITE_DIR, "data.js"), "w", encoding="utf-8") as f:
        f.write("window.VLAB_REPORT = ")
        json.dump(rep, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")

    # 3b) 行情矩阵 —— 纯前端沙盒的数据源
    #     Pages 没有后端，``fetch("api/sandbox")`` 必然 404。
    #     把**处理后**的行情（货币基金合成、分红近似、美元换人民币
    #     全部已应用）随站点发布，让浏览器里的 sandbox.js 直接回测。
    market = _market_payload(series)
    market["meta"]["generated_at"] = rep.get("generated_at")
    with open(os.path.join(SITE_DIR, "market.js"), "w", encoding="utf-8") as f:
        f.write("window.VLAB_MARKET = ")
        json.dump(market, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";\n")

    # 3c) 前端回测引擎（纯 JS，与 Python 引擎口径由 node 对拍锁死）
    sandbox_js = os.path.join(WEB_DIR, "sandbox.js")
    if os.path.exists(sandbox_js):
        shutil.copy(sandbox_js, os.path.join(SITE_DIR, "sandbox.js"))
    else:
        print(f"! 缺少 {sandbox_js}，纯前端沙盒将不可用")

    # 4) 免责声明单独的纯文本文件，方便被引用
    with open(os.path.join(SITE_DIR, "DISCLAIMER.txt"), "w", encoding="utf-8") as f:
        f.write(rep["disclaimer_zh"] + "\n\n" + rep["disclaimer_en"] + "\n")

    # 5) 同步到 docs/ —— GitHub Pages 配置的发布目录是 /docs
    #    （见仓库 Settings → Pages → Source: main /docs）。
    #    site/ 是构建中间产物，docs/ 才是真正上线的那一份。
    #    注意：只覆盖同名文件，不删除 docs/ 里的额外文档
    #    （GROWTH.md、POST_zh.md 等）。
    if os.path.isdir(DOCS_DIR):
        os.makedirs(DOCS_DIR, exist_ok=True)
        for n in sorted(os.listdir(SITE_DIR)):
            shutil.copy(os.path.join(SITE_DIR, n), os.path.join(DOCS_DIR, n))
        print(f"✓ 已同步到 Pages 发布目录：{DOCS_DIR}")
    else:
        print(f"! 未找到 {DOCS_DIR}，跳过同步")

    size = sum(
        os.path.getsize(os.path.join(SITE_DIR, n)) for n in os.listdir(SITE_DIR)
    )
    print(f"✓ 站点已构建：{SITE_DIR}  ({size/1024:.0f} KB)")
    for n in sorted(os.listdir(SITE_DIR)):
        p = os.path.join(SITE_DIR, n)
        print(f"    {n:20} {os.path.getsize(p)/1024:8.1f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(build())
