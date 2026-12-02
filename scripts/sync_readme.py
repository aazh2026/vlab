#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 ``docs/report.json`` 现算 README 与 ``docs/POST_zh.md`` 里的回测结论数字。

为什么要有这个脚本
------------------
这些数字以前是**手抄进文档的快照**。数据一刷新，文档就开始说谎 ——
面板上写着标普500 年化 13.67%，README 表格里还写着 13.75%。
同一个项目两个数字打架，读者只能挑一个信，而挑哪个全看他打开的是哪一页。

这已经是本项目第三次栽在同一类坑上了（见 ``docs/GROWTH.md``）：
「曾经正确的数字被人手抄一次，就再也不跟着变化」。

两种标记
--------
**块标记** —— 用于独立成段的表格 / 列表::

    <!-- vlab:win-a-table:start -->
    ...生成内容...
    <!-- vlab:win-a-table:end -->

**行标记** —— 用于**表格内部**的行。块标记会把 Markdown 表格打断，
所以表格里的行用行标记，注释挂在行尾（渲染时不可见）::

    | 年化 6.78% | **7.87%** | <!-- vlab:fix-cagr-row -->

行标记也可以用在表格外的单独一行（整行被替换，标记保留）：

    | 年化 6.78% | **7.87%** | <!-- vlab:fix-cagr-row -->

用法::

    python3 scripts/sync_readme.py          # 写回文件
    python3 scripts/sync_readme.py --check  # 只检查；不一致则退出码 1

``--check`` 会被 ``tests/test_docs.py`` 和 CI 调用，所以文档漂移会让构建变红。
"""
from __future__ import annotations

import json
import os
import re
import sys
import gzip
from typing import Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_PATH = os.path.join(ROOT, "docs", "report.json")
README = os.path.join(ROOT, "README.md")
README_EN = os.path.join(ROOT, "README.en.md")
POST = os.path.join(ROOT, "docs", "POST_zh.md")
GROWTH = os.path.join(ROOT, "docs", "GROWTH.md")

# 窗口 A / B 各挑哪些策略进表 —— 这是作者的选择，不是排名
WIN_A_KEYS = ["spy", "gold", "dividend", "eq12", "steve_gold", "steve",
              "6040", "csi300"]
WIN_B_KEYS = ["spy", "eq12", "eq7", "steve_gold", "steve", "csi300"]
STEVE_KEYS = ("steve", "steve_gold")

# 「我最初报的数字」是历史快照（bug 时代的输出），不随数据刷新而变
OLD_CAGR = 6.78          # 百分数
OLD_MAXDD = -13.0        # 百分数


# ---------------------------------------------------------------- helpers

def _pct(x: float) -> str:
    return "%.2f%%" % (x * 100.0)


def _money(x: float) -> str:
    return "¥%s" % format(int(round(x)), ",")


def _strat(rep: Dict, win: str, key: str) -> Dict:
    return rep["windows"][win]["strategies"][key]


def _metrics(rep: Dict, win: str, key: str) -> Dict:
    return _strat(rep, win, key)["metrics"]


def _methodology(rep: Dict, needle: str) -> Dict:
    for e in rep.get("methodology", []):
        if needle in (e.get("title_zh") or ""):
            return e
    return {}


def _years(rep: Dict, win: str) -> int:
    """窗口跨度（日历年）。2008-07 ~ 2026-11 -> 18 年。"""
    w = rep["windows"][win]
    start = str(w.get("start") or "")
    end = str(w.get("end") or "")
    if len(start) >= 4 and len(end) >= 4:
        return int(end[:4]) - int(start[:4])
    return 0


def _dw(s: str) -> int:
    """显示宽度：中文/全角算 2 列（终端里等宽对齐用）。"""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in s)


def _pad(s: str, width: int) -> str:
    return s + " " * max(0, width - _dw(s))


def _momentum(rep: Dict) -> Dict:
    return rep.get("momentum_demo") or {}


def _proxy(rep: Dict) -> Dict:
    return rep.get("proxy") or {}


def _n_strategies(rep: Dict) -> str:
    """面板里一共画了几条策略曲线（两个窗口加起来）。

    这是个**会变**的计数：加一条策略，README 里"26 条"就该跟着变。
    """
    wins = rep.get("windows") or {}
    return str(sum(len((w or {}).get("strategies") or {}) for w in wins.values()))


def _win_b_days(rep: Dict) -> str:
    """窗口 B 的交易日数（**窗口本身**，不是某条策略的曲线点数）。

    之前手写的是 4780 —— 那是 Steve 曲线的点数，窗口其实有 4781 天。
    这种差一位的数字，正是手抄出来的。
    """
    w = (rep.get("windows") or {}).get("B") or {}
    return str(w.get("days") or 0)


def _win_b_span(rep: Dict) -> str:
    """窗口 B 的起止月份（2008-07 ~ 2026-11）。"""
    w = (rep.get("windows") or {}).get("B") or {}
    return "%s ~ %s" % (str(w.get("start") or "")[:7], str(w.get("end") or "")[:7])


def _test_count(rep: Dict) -> str:
    """仓库里有多少个回归测试 —— 现数（跑一次测试发现，不执行）。

    这是个**计数类数字**：加一个测试，文档里的"198 个测试"就旧了。
    以前它靠人手同步，漏一次就等于对外撒谎。

    这里数的是**测试方法本身**，分类也来自测试文件名 ——
    于是"策略 49 + 房产 35 + …"那份明细再也不用人手维护。
    """
    return str(_test_total())


# 测试文件 → 文档里的分类名（中文 / 英文）。
TEST_CATEGORIES = [
    ("策略", "strategy", "test_regressions.py"),
    ("房产", "property", "test_property.py"),
    ("有效性", "validation", "test_validate.py"),
    ("沙盒", "sandbox", "test_sandbox.py"),
    ("前后端对拍", "parity", "test_parity.py"),
    ("代理", "proxy", "test_proxy.py"),
    ("汇率", "fx", "test_fx.py"),
    ("来源与语义", "provenance", "test_provenance.py"),
    ("校验与体检", "input-contract", "test_validation.py"),
    ("决策契约", "decision-contract", "test_decision.py"),
    ("账户状态", "account-state", "test_account.py"),
    ("数据", "data", "test_datasource.py"),
    ("文档", "docs", "test_docs.py"),
    ("时间一致性", "time-consistency", "test_time_consistency.py"),
    ("领域基础", "domain-core", "test_domain_core.py"),
    ("财富模型", "wealth-model", "test_domain_models.py"),
    ("财富引擎", "wealth-engine", "test_wealth_engine.py"),
    ("接口契约", "api-contract", "test_api_v1.py"),
    ("持久化", "persistence", "test_persistence.py"),
    ("账本", "ledger", "test_ledger.py"),
    ("导入", "imports", "test_imports.py"),
    ("行情", "market-data", "test_market_data.py"),
    ("安全", "security", "test_security.py"),
    ("性能", "performance", "test_performance.py"),
]

_TEST_COUNT_CACHE: Dict[str, int] = {}


def _count_tests_in(filename: str) -> int:
    """数一个测试文件里有多少个测试方法（只发现，不执行）。"""
    if filename in _TEST_COUNT_CACHE:
        return _TEST_COUNT_CACHE[filename]
    import unittest
    loader = unittest.TestLoader()
    suite = loader.discover(os.path.join(ROOT, "tests"), pattern=filename)
    stack, total = [suite], 0
    while stack:
        s = stack.pop()
        for t in s:
            if isinstance(t, unittest.TestSuite):
                stack.append(t)
            else:
                total += 1
    _TEST_COUNT_CACHE[filename] = total
    return total


def _test_total() -> int:
    return sum(_count_tests_in(f) for _, _, f in TEST_CATEGORIES)


def _row_test_breakdown_zh(rep: Dict) -> str:
    """中文版测试明细：总数 + 分类拆解（全部现数）。"""
    parts = ["%s %d" % (zh, _count_tests_in(f)) for zh, _, f in TEST_CATEGORIES]
    return "%d 个测试（%s）" % (_test_total(), " + ".join(parts))


def _row_test_breakdown_post(rep: Dict) -> str:
    """投放稿用：同一份明细，但措辞是"个回归测试"。"""
    parts = ["%s %d" % (zh, _count_tests_in(f)) for zh, _, f in TEST_CATEGORIES]
    return "%d 个回归测试（%s）" % (_test_total(), " + ".join(parts))


def _row_test_breakdown_en(rep: Dict) -> str:
    """英文版测试明细：总数 + 分类拆解（全部现数）。"""
    parts = ["%s %d" % (en, _count_tests_in(f)) for _, en, f in TEST_CATEGORIES]
    return "%d tests (%s)" % (_test_total(), " + ".join(parts))


def _row_tests_badge(rep: Dict) -> str:
    """徽章上的测试数 —— 现数（以前是人手同步的）。"""
    return ("[![Tests](https://img.shields.io/badge/tests-%d%%20passing-3ddc97)]"
            "(https://github.com/aazh2026/vlab/actions/workflows/ci.yml)"
            % _test_total())


def _count_array_items(src: str, marker: str = "const items = [") -> int:
    """数一个 JS 数组字面量的**顶层元素个数**（纯函数，可单测）。

    两个坑（都踩过）：

    1. **字符串里的括号不能算**。``t("谷底 ${…}", …)`` 里全是括号和逗号，
       所以扫描时要跳过字符串与模板字面量（模板里的 ``${…}`` 整体跳过）。
    2. **尾逗号不能算元素**。``items`` 数组最后一个元素后面跟着一个逗号
       （prettier 风格），数"顶层逗号 + 1"会多算一张卡片。
       所以要判断数组收尾前那个逗号是不是**尾逗号** —— 是就减掉。

    抽成纯函数是为了能拿合成输入单测它 —— 这个数法出过一次 bug
    （尾逗号把 8 数成 9），所以它得有守卫。
    """
    m = re.search(re.escape(marker), src)
    if not m:
        raise SystemExit("找不到数组字面量：%s" % marker)
    depth = 0
    count = 0
    quote = None
    end = -1
    i = m.end() - 1
    while i < len(src):
        ch = src[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                end = i
                break
        elif ch == "," and depth == 1:
            count += 1
        i += 1
    if end < 0:
        raise SystemExit("数组字面量括号没配平：%s" % marker)
    # 数组收尾前如果还挂着一个逗号，那是尾逗号，不算元素分隔。
    if src[:end].rstrip().endswith(","):
        count -= 1
    return count + 1  # 最后一个元素后面没有分隔逗号


def kpi_items_count() -> int:
    """数 KPI 卡片有几张 —— 现数（从 React 源码里数）。

    2026-12-01 起前端迁到 React，KPI 列表在
    ``webapp/src/panels/KpiRow.jsx`` 的 ``items`` 数组里。
    这里按**括号配平**数顶层元素，而不是数"以 [ 开头的行" ——
    后者一改缩进就失效，而缩进一改 README 上的数字就悄悄错了。

    这个函数被 ``tests/test_docs.py`` 直接 import 用：两边必须用同一个
    数法，否则文档测试和 README 生成器会各数各的。
    """
    path = os.path.join(ROOT, "webapp", "src", "panels", "KpiRow.jsx")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    return _count_array_items(src, "const items = [")


def _kpi_count(rep: Dict) -> str:
    """面板上有几张 KPI 卡片 —— 现数（从 React 源码里数）。

    改一次 KPI 布局，README 顶上那句"8 个 KPI"就旧了。
    """
    return str(kpi_items_count())


def _demo_seconds(rep: Dict) -> str:
    """演示动图有多长（秒）—— 现数（读动画 WebP 的每帧时长）。

    动画 WebP 的每个 ANMF 块里都带 3 字节的帧时长，加起来就是全长。
    """
    import struct
    path = os.path.join(ROOT, ".github", "assets", "demo.webp")
    with open(path, "rb") as fh:
        data = fh.read()
    off, total_ms = 12, 0
    while off + 8 <= len(data):
        fourcc = data[off:off + 4]
        size = struct.unpack("<I", data[off + 4:off + 8])[0]
        if fourcc == b"ANMF":
            body = data[off + 8:off + 8 + size]
            total_ms += body[12] | (body[13] << 8) | (body[14] << 16)
        off += 8 + size + (size & 1)
    return str(int(round(total_ms / 1000.0)))


def _market_gzip_kb(rep: Dict) -> str:
    """随站点发布的行情矩阵有多大（gzip 后，KB）—— 现数。

    这条数字以前是手抄的：文档写 613 KB，实际早就 721 KB 了（矩阵里加过
    东西）。手抄的体积数字跟手抄的回测数字一样危险，所以现算。
    """
    path = os.path.join(ROOT, "docs", "market.js")
    with open(path, "rb") as fh:
        raw = fh.read()
    packed = gzip.compress(raw, 9, mtime=0)
    return str(int(round(len(packed) / 1024.0)))


# ---------------------------------------------------------------- blocks

def _strategy_table(rep: Dict, win: str, keys: List[str], lang: str = "zh") -> str:
    data = [(k, _strat(rep, win, k)) for k in keys]
    best_cagr = max(s["metrics"]["cagr"] for _, s in data)
    best_sharpe = max(s["metrics"]["sharpe"] for _, s in data)
    if lang == "en":
        lines = ["| Strategy | CAGR | Max drawdown | Sharpe | Final equity |",
                 "|---|---|---|---|---|"]
    else:
        lines = ["| 策略 | 年化 | 最大回撤 | 夏普 | 期末净值 |",
                 "|---|---|---|---|---|"]
    for key, s in data:
        mm = s["metrics"]
        is_steve = key in STEVE_KEYS
        label = (s.get("label_en") if lang == "en" else s.get("label")) or s.get("label", "")
        name = "**%s**" % label if is_steve else label
        cagr = _pct(mm["cagr"])
        if mm["cagr"] == best_cagr:
            cagr = "**%s**" % cagr
        dd = _pct(mm["maxdd"])
        if is_steve:
            dd = "**%s**" % dd
        sharpe = "%.2f" % mm["sharpe"]
        if mm["sharpe"] == best_sharpe:
            sharpe = "**%s**" % sharpe
        lines.append("| %s | %s | %s | %s | %s |"
                     % (name, cagr, dd, sharpe, _money(s["final_eq"])))
    return "\n".join(lines)


def _block_universe_table(rep: Dict) -> str:
    """README 的资产池表：可用起点与备注全部现算。

    这张表以前是手抄的，"首个交易日"那一列其实抄的是**早期缓存的起点**
    （2014-01-02 那一批）—— 既不是上市日，也不是引擎真正能用的起点。
    现在每个数字都来自 ``docs/report.json`` 的 ``universe_table``，
    数据一刷新，表格跟着刷新。
    """
    tbl = rep.get("universe_table") or []
    if not tbl:
        raise SystemExit("report.json 里没有 universe_table —— "
                         "请先跑 `python3 scripts/build_site.py`")
    lines = ["| 代码 | 名称 | 类别 | 原始起点 | 可用起点 | 备注 |",
             "|---|---|---|---|---|---|"]
    for r in tbl:
        first = r.get("usable_first") or "—"
        if r.get("anchor"):
            first = "**%s**" % first
        note = r.get("note") or ""
        lines.append("| `%s` | %s | %s | %s | %s | %s |"
                     % (r["code"], r.get("name", ""),
                        r.get("class_zh", r.get("class", "")),
                        r.get("raw_first") or "—", first, note))
    return "\n".join(lines)


def _block_win_a(rep: Dict) -> str:
    return _strategy_table(rep, "A", WIN_A_KEYS)


def _block_win_b(rep: Dict) -> str:
    return _strategy_table(rep, "B", WIN_B_KEYS)


def _block_win_a_en(rep: Dict) -> str:
    return _strategy_table(rep, "A", WIN_A_KEYS, "en")


def _block_win_b_en(rep: Dict) -> str:
    return _strategy_table(rep, "B", WIN_B_KEYS, "en")


def _block_conclusion_en(rep: Dict) -> str:
    """英文版「结论说实话就是」三条 bullet。"""
    b_steve = _metrics(rep, "B", "steve")
    b_300 = _metrics(rep, "B", "csi300")
    b_spy = _metrics(rep, "B", "spy")
    a_steve = _metrics(rep, "A", "steve")
    a_gold = _metrics(rep, "A", "steve_gold")
    gap = b_spy["cagr"] - b_steve["cagr"]
    gold_pp = (a_gold["cagr"] - a_steve["cagr"]) * 100.0
    return "\n".join([
        "- Window B spans %d years and includes the 2008 crash: the Steve "
        "allocation draws down **%s**, while pure CSI 300 is **%s** and pure "
        "S&P 500 is **%s**"
        % (_years(rep, "B"), _pct(b_steve["maxdd"]), _pct(b_300["maxdd"]),
           _pct(b_spy["maxdd"])),
        "- The price is **%.2f percentage points** of CAGR (%s vs %s)"
        % (gap * 100.0, _pct(b_steve["cagr"]), _pct(b_spy["cagr"])),
        "- **Gold banding barely helps** (%+.2f pp of CAGR, drawdown %s → %s)"
        % (gold_pp, _pct(a_steve["maxdd"]), _pct(a_gold["maxdd"])),
    ])


def _block_methodology_en(rep: Dict) -> str:
    """英文版方法学清单：状态 + 标题 + 说明，全部取自 report.json。"""
    lines = []
    for e in rep.get("methodology") or []:
        status = (e.get("status") or "").upper()
        title = e.get("title_en") or ""
        detail = e.get("detail_en") or ""
        lines.append("- **%s** — %s: %s" % (status, title, detail))
    return "\n".join(lines)


def _block_conclusion(rep: Dict) -> str:
    """README「结论说实话就是」四条 bullet。"""
    b_steve = _metrics(rep, "B", "steve")
    b_300 = _metrics(rep, "B", "csi300")
    b_spy = _metrics(rep, "B", "spy")
    a_steve = _metrics(rep, "A", "steve")
    a_gold = _metrics(rep, "A", "steve_gold")
    ma200 = _methodology(rep, "MA200")
    gap = b_spy["cagr"] - b_steve["cagr"]
    gold_pp = (a_gold["cagr"] - a_steve["cagr"]) * 100.0
    lines = [
        "- 窗口 B 跨 %d 年含 2008 危机：Steve 配置回撤 **%s**，"
        "同期纯沪深300 是 **%s**、纯标普500 是 **%s**"
        % (_years(rep, "B"), _pct(b_steve["maxdd"]), _pct(b_300["maxdd"]),
           _pct(b_spy["maxdd"])),
        "- 代价是年化少赚 **%s 个百分点**（%s vs %s）"
        % ("%.2f" % (gap * 100.0), _pct(b_steve["cagr"]), _pct(b_spy["cagr"])),
        "- **黄金分档择时只小幅改善**（年化 %+.2fpp，回撤 %s → %s）"
        % (gold_pp, _pct(a_steve["maxdd"]), _pct(a_gold["maxdd"])),
    ]
    if ma200:
        lines.append("- **%s** —— %s" % (ma200.get("title_zh", ""),
                                        ma200.get("detail_zh", "")))
    return "\n".join(lines)


def _row_fix_summary(rep: Dict) -> str:
    """README 开头「我最初报的数字 vs 修复后的真实数字」那一行。"""
    mm = _metrics(rep, "A", "steve")
    diff = abs(OLD_MAXDD) - abs(mm["maxdd"]) * 100.0
    return ("| 年化 %.2f%%，最大回撤 %.0f%% | 年化 %s，最大回撤 **%s** | "
            "**回撤差了 %.2f 个百分点** |"
            % (OLD_CAGR, OLD_MAXDD, _pct(mm["cagr"]), _pct(mm["maxdd"]), diff))


def _row_fix_maxdd(rep: Dict) -> str:
    mm = _metrics(rep, "A", "steve")
    diff = abs(OLD_MAXDD) - abs(mm["maxdd"]) * 100.0
    ratio = abs(OLD_MAXDD) / (abs(mm["maxdd"]) * 100.0)
    return ("| 最大回撤 | **%.0f%%** | **%s** | **差 %.2f 个百分点**"
            "（比例 %.2f 倍） |"
            % (OLD_MAXDD, _pct(mm["maxdd"]), diff, ratio))


def _row_fix_cagr(rep: Dict) -> str:
    mm = _metrics(rep, "A", "steve")
    return ("| 年化 | %.2f%% | **%s** | 差 %.2f 个百分点 |"
            % (OLD_CAGR, _pct(mm["cagr"]), mm["cagr"] * 100.0 - OLD_CAGR))


def _row_post_cagr(rep: Dict) -> str:
    mm = _metrics(rep, "A", "steve")
    return "| 年化 | %.2f%% | **%s** |" % (OLD_CAGR, _pct(mm["cagr"]))


def _row_post_maxdd(rep: Dict) -> str:
    mm = _metrics(rep, "A", "steve")
    return "| 最大回撤 | **%.0f%%** | **%s** |" % (OLD_MAXDD, _pct(mm["maxdd"]))


def _row_post_fix_diff(rep: Dict) -> str:
    mm = _metrics(rep, "A", "steve")
    diff = abs(OLD_MAXDD) - abs(mm["maxdd"]) * 100.0
    return "回撤差了 **%.2f 个百分点**（不是 4 倍）。" % diff


def _block_post_fix_note(rep: Dict) -> str:
    return "早期版本这里写成“回撤被低估了 4 倍”——**这正是本项目要消灭的那类单位混用错误**，修正于此。"


def _block_post_conclusion(rep: Dict) -> str:
    """POST_zh 窗口 B 的结论 bullet 列表。"""
    order = [("steve", "Steve 配置（静态）"),
             ("steve_gold", "Steve 配置 + 黄金择时"),
             ("eq12", "12 资产等权"),
             ("spy", "纯标普500"),
             ("csi300", "纯沪深300 ETF")]
    lines = []
    for key, label in order:
        s = _strat(rep, "B", key)
        mm = s["metrics"]
        if key in ("steve", "steve_gold"):
            lines.append("- %s：年化 **%s**，最大回撤 **%s**，夏普 %.2f"
                         % (label, _pct(mm["cagr"]), _pct(mm["maxdd"]),
                            mm["sharpe"]))
        elif key == "eq12":
            lines.append("- %s：年化 %s，回撤 %s"
                         % (label, _pct(mm["cagr"]), _pct(mm["maxdd"])))
        else:
            lines.append("- %s：年化 **%s**，回撤 **%s**"
                         % (label, _pct(mm["cagr"]), _pct(mm["maxdd"])))
    return "\n".join(lines)


def _block_post_prose(rep: Dict) -> str:
    """POST_zh 结论段落里的两句带数字的话。"""
    b_steve = _metrics(rep, "B", "steve")
    b_300 = _metrics(rep, "B", "csi300")
    b_spy = _metrics(rep, "B", "spy")
    gap = b_spy["cagr"] - b_steve["cagr"]
    return "\n\n".join([
        "跨 %d 年含 2008 危机，回撤只有 %s，同期沪深300 是 %s、标普500 是 %s。"
        % (_years(rep, "B"), _pct(b_steve["maxdd"]), _pct(b_300["maxdd"]),
           _pct(b_spy["maxdd"])),
        "代价是**年化少赚 %.2f 个百分点**。" % (gap * 100.0),
    ])


def _block_post_bad(rep: Dict) -> str:
    """POST_zh「另外两个诚实的坏消息」两条。"""
    a_steve = _metrics(rep, "A", "steve")
    a_gold = _metrics(rep, "A", "steve_gold")
    gold_pp = (a_gold["cagr"] - a_steve["cagr"]) * 100.0
    ma200 = _methodology(rep, "MA200")
    lines = [
        "- **黄金分档择时基本没用** —— 年化只提升 %.2fpp，回撤 %s → %s"
        % (abs(gold_pp), _pct(a_steve["maxdd"]), _pct(a_gold["maxdd"])),
    ]
    if ma200:
        lines.append("- **%s** —— %s" % (ma200.get("title_zh", ""),
                                        ma200.get("detail_zh", "")))
    return "\n".join(lines)


# ------------------------------------------------------- 现算块与现算行

def _block_sweep(rep: Dict) -> str:
    """overfit gap 的实测三行（来自 report.json 里的 momentum_demo）。"""
    d = _momentum(rep)
    sel = d.get("selected") or {}
    orc = d.get("oracle_params") or {}
    lab1 = "样本内最优 lookback=%s" % sel.get("lookback")
    lab2 = "先知基线 lookback=%s" % orc.get("lookback")
    lab3 = "overfit gap"
    w = max(_dw(lab1), _dw(lab2), _dw(lab3))
    return "\n".join([
        "%s  →  样本外夏普 %.3f"
        % (_pad(lab1, w), d.get("selected_oos_metric") or 0.0),
        "%s  →  样本外夏普 %.3f"
        % (_pad(lab2, w), d.get("oracle_oos_metric") or 0.0),
        "%s  =  %.3f" % (_pad(lab3, w), d.get("overfit_gap") or 0.0),
    ])


def _block_validate_output(rep: Dict) -> str:
    """`vlab validate` 的真实输出（构建期跑出来的原文，逐字复制）。"""
    return (_momentum(rep).get("validate_text") or "").strip()


def _block_headline_en(rep: Dict) -> str:
    b_steve = _metrics(rep, "B", "steve")
    b_300 = _metrics(rep, "B", "csi300")
    b_spy = _metrics(rep, "B", "spy")
    a_steve = _metrics(rep, "A", "steve")
    a_gold = _metrics(rep, "A", "steve_gold")
    gap = (b_spy["cagr"] - b_steve["cagr"]) * 100.0
    gold_pp = (a_gold["cagr"] - a_steve["cagr"]) * 100.0
    return "\n\n".join([
        "Across an %d-year window containing the 2008 crisis, the tested allocation "
        "holds drawdown to **%s**, versus **%s** for the CSI 300 ETF and **%s** for "
        "the S&P 500. The price is **%.2f percentage points of annual return** "
        "(%s vs %s)."
        % (_years(rep, "B"), _pct(b_steve["maxdd"]), _pct(b_300["maxdd"]),
           _pct(b_spy["maxdd"]), gap, _pct(b_steve["cagr"]), _pct(b_spy["cagr"])),
        "Two honest negatives are documented rather than hidden: the gold-banding "
        "overlay adds only ~%.2fpp of CAGR, and the MA200 trend-risk layer "
        "measurably does nothing." % gold_pp,
    ])


def _split_pairs(rep: Dict):
    """方法学条目里现算的切分点对比：[(切分日, 样本内夏普, 样本外夏普, 衰减)]。"""
    m = _methodology(rep, "样本外结论取决于切分点")
    detail = m.get("detail_zh") or ""
    out = []
    for d, a, b, delta in re.findall(
            r"切在 (\S+) 夏普 ([\d.]+)→([\d.]+)（([+-][\d.]+)）", detail):
        out.append((d, a, b, delta))
    return out


def _row_bug_story(rep: Dict) -> str:
    """「说法跟不上数据」那段：面板写死的旧结论 vs 现在的现算值。"""
    pairs = _split_pairs(rep)
    if pairs:
        _, a, b, delta = pairs[-1]
        current = "**%s → %s（%s）**" % (a, b, delta.replace("-", "−"))
    else:
        current = "**（以报告为准）**"
    return ("还有一类问题不是算错，而是**说法跟不上数据**。面板的「方法论与已知局限」"
            "曾经写死一句「样本内夏普 0.50 → 样本外 0.89，未见衰减」，而同一页的沙盒"
            "面板用当期数据算出来是 %s。两个结论同屏出现，谁先看到都会觉得这个站在自欺"
            " —— 而它恰恰是拿\"诚实\"当卖点的。" % current)


def _row_split_points(rep: Dict) -> str:
    """根因那段：切分点现算，不再手抄。"""
    pairs = _split_pairs(rep)
    if pairs:
        seg = "，".join("切在 `%s` 是 %s→%s" % (d, a, b) for d, a, b, _ in pairs)
    else:
        seg = "两个切分点的结果见报告"
    return ("根因是那句话原本是**字面量**。现在样本外结论与费率敏感性都在构建期现算："
            "同一条配置分别在 50%% 与 70%% 两处切分，两次结果都摊开写 —— %s。"
            "**结论随切分点翻转**，所以页面直说「单点样本外检验不能当作稳健性证据」，"
            "而不是挑一个好看的写上去。这条由 `TestMethodologyIsComputed` 钉死："
            "静态列表里一旦再出现写死的样本外/费率数字，测试就红。" % seg)


def _block_post_property(rep: Dict) -> str:
    """POST_zh 房产占位假设的三条结论（现算，不再手抄）。"""
    b = ((rep.get("property") or {}).get("base") or {})
    s = b.get("sensitivity") or {}
    a = b.get("assumptions") or {}
    net = (b.get("net_rent_yield") or 0.0) * 100.0
    carry = (b.get("carry") or 0.0) * 100.0
    diff = abs(b.get("final_diff") or 0.0) / 10000.0
    years = b.get("horizon_years") or 0
    return "\n".join([
        "- 净租金回报 %.2f%%，房贷利率 %.1f%% → **carry %s**"
        % (net, (a.get("mortgage_rate") or 0.0) * 100.0,
           ("%+.2f%%" % carry).replace("-", "−")),
        "- %d 年后持房比持币少约 **%.1f 万**" % (years, diff),
        "- 但敏感性网格 %d 格里只有 %d 格持房占优 → **结论不稳健**"
        % (s.get("total", 0), s.get("sign_positive_count", 0)),
    ])


def _row_one_number(rep: Dict) -> str:
    b_steve = _metrics(rep, "B", "steve")
    b_spy = _metrics(rep, "B", "spy")
    gap = (b_spy["cagr"] - b_steve["cagr"]) * 100.0
    dd = int(round(abs(b_steve["maxdd"]) * 100.0))
    return ("**如果你只想看一个数字**：这套配置的价值是**把回撤压到约 −%d%%**，"
            "代价是每年少约 %.2f 个百分点收益。它不是\"更好的赚钱方法\"，"
            "是\"活下来的方法\"。" % (dd, gap))


def _row_one_number_en(rep: Dict) -> str:
    b_steve = _metrics(rep, "B", "steve")
    b_spy = _metrics(rep, "B", "spy")
    gap = (b_spy["cagr"] - b_steve["cagr"]) * 100.0
    dd = int(round(abs(b_steve["maxdd"]) * 100.0))
    return ("**If you only read one number**: this allocation's job is to hold "
            "drawdown near **−%d%%**, and the price is about **%.2f percentage "
            "points of annual return**. It is not a better way to make money; "
            "it is a way to survive." % (dd, gap))


def _row_gap_formula(rep: Dict) -> str:
    return ("- `overfit_gap = oracle_oos − selected_oos`"
            "（恒 ≥ 0：越大说明样本内挑出来的越可能只是运气）")


def _row_window_a(rep: Dict) -> str:
    w = rep["windows"]["A"]
    return "- **窗口 A｜%s（%s ~ %s）** — %s" % (w["label"], w["start"], w["end"],
                                                 w["note"])


def _row_window_b(rep: Dict) -> str:
    w = rep["windows"]["B"]
    return "- **窗口 B｜%s（%s ~ %s）** — %s" % (w["label"], w["start"], w["end"],
                                                 w["note"])


def _row_window_a_en(rep: Dict) -> str:
    w = rep["windows"]["A"]
    return ('- **Window A (%s → %s)** — "%s": %s'
            % (w["start"], w["end"], w.get("label_en", ""), w.get("note_en", "")))


def _row_window_b_en(rep: Dict) -> str:
    w = rep["windows"]["B"]
    return ('- **Window B (%s → %s)** — "%s": %s'
            % (w["start"], w["end"], w.get("label_en", ""), w.get("note_en", "")))


def _row_limit_gold(rep: Dict) -> str:
    a_steve = _metrics(rep, "A", "steve")
    a_gold = _metrics(rep, "A", "steve_gold")
    pp = (a_gold["cagr"] - a_steve["cagr"]) * 100.0
    return ("| **黄金分档择时收益有限** | 年化仅 %+.2fpp，回撤改善不明显；"
            "复杂度可能不划算 |" % pp)


def _row_limit_grid(rep: Dict) -> str:
    m = _methodology(rep, "网格搜索")
    d = _momentum(rep)
    title = m.get("title_zh") or "网格搜索最优解过拟合"
    gap = d.get("overfit_gap")
    if gap is None:
        body = m.get("detail_zh") or ""
    else:
        body = ("样本内挑出的最优参数到了样本外掉 %.3f 夏普（overfit gap），"
                "先知基线才是上界" % gap)
    return "| **%s** | %s |" % (title, body)


def _row_limit_proxy(rep: Dict) -> str:
    px = _proxy(rep)
    cand = {c["code"]: c for c in (px.get("candidates") or [])}
    acc = ["%s←%s" % (c, cand[c]["proxy"]) for c in (px.get("accepted") or [])
           if c in cand]
    rej = ["%s←%s（%s）" % (r["code"], r["proxy"], r["reason"])
           for r in (px.get("rejected") or [])]
    nop = ["%s（%s）" % (n["code"], n["reason"])
           for n in (px.get("no_proxy") or [])]
    th = px.get("thresholds") or {}
    parts = []
    if acc:
        parts.append("已代理：" + "、".join(acc))
    if rej:
        parts.append("已拒绝：" + "、".join(rej))
    if nop:
        parts.append("无代理：" + "、".join(nop))
    parts.append("门槛：相对漂移 ±%.0f%%/年、接缝跳变 ≤%.0f%%"
                 % (th.get("max_drift", 0.0) * 100.0,
                    th.get("max_seam", 0.0) * 100.0))
    return ("| **ETF 早期历史依赖指数代理** | 窗口 B 用**同一指数**的同口径历史补齐"
            "上市前那段，并逐对检验相对漂移与接缝连续性。%s |" % "；".join(parts))


def _row_limit_cash(rep: Dict) -> str:
    chk = rep.get("cash_check") or {}
    wins = chk.get("windows") or {}
    apy = chk.get("cash_apy", 0.018)
    parts = []
    for wk in ("A", "B"):
        row = wins.get(wk)
        if not row:
            continue
        off = row.get("off") or {}
        on = row.get("on") or {}
        parts.append("窗口 %s：年化 %s → **%s**（%+.2f pp），累计多 %s 元"
                     % (wk, _pct(off.get("cagr", 0.0)), _pct(on.get("cagr", 0.0)),
                        row.get("delta_cagr_pp", 0.0),
                        _money(row.get("delta_eq", 0.0))))
    return ("| **闲置现金默认不计息** | 引擎默认 `cash_apy=0`（保守口径）。面板曾显示"
            "\"按货币基金计息\"却从未计息 —— 该谎话已删除，改为显式的\"闲置现金年化利率\""
            "输入框（默认 0%%），并在结果里如实披露利息金额。实测影响（Steve 配置，"
            "按 %.1f%% 计息）：%s |"
            % (apy * 100.0, "；".join(parts)))


#: 汇率来源的显示名。**必须来自报告里记录的来源**，不能写死 ——
#: 写死过一次（写着 Yahoo，实际抓的是 ECB 参考汇率），结果文档在撒谎。
FX_SOURCE_ZH = {
    "ecb": "ECB 参考汇率 frankfurter.app",
    "yahoo": "Yahoo `CNY=X`",
    "unknown": "来源未记录",
}

FX_SOURCE_EN = {
    "ecb": "ECB reference rates from frankfurter.app",
    "yahoo": "Yahoo `CNY=X`",
    "unknown": "source not recorded",
}


def _fx_source_label(rep: Dict, table: Dict) -> str:
    fx = rep.get("fx") or {}
    src = fx.get("source") or "unknown"
    return table.get(src, table["unknown"])


def _row_limit_fx(rep: Dict) -> str:
    fx = rep.get("fx") or {}
    chk = rep.get("fx_check") or {}
    off = chk.get("off") or {}
    on = chk.get("on") or {}
    src = _fx_source_label(rep, FX_SOURCE_ZH)
    return ("| **美元资产已做汇率换算** | ✅ 已修复：`engine.load_series()` 用缓存的 "
            "USDCNY（%s，%d 个日点）把美元价换算成人民币。Steve 配置实测："
            "年化 %s → **%s**，回撤 %s → **%s**。影响不大是因为人民币贬值与美股走弱"
            "部分抵消 |"
            % (src, fx.get("n_points", 0), _pct(off.get("cagr", 0.0)),
               _pct(on.get("cagr", 0.0)), _pct(off.get("maxdd", 0.0)),
               _pct(on.get("maxdd", 0.0))))


def _row_limit_fx_en(rep: Dict) -> str:
    fx = rep.get("fx") or {}
    src = _fx_source_label(rep, FX_SOURCE_EN)
    return ("| **USD assets are converted** | `engine.load_series()` converts USD "
            "prices to CNY with the cached USDCNY series (%s, %d daily points) |"
            % (src, fx.get("n_points", 0)))


def _row_limit_fx_start(rep: Dict) -> str:
    fx = rep.get("fx") or {}
    return ("| **汇率数据起点 %s** | 早于全部美股标的上市日（2001-01-02），"
            "所以当前数据里**没有**\"缺汇率就保留美元原价\"的混合计价；"
            "汇率序列共 %d 个日点（%s ~ %s） |"
            % (fx.get("start", ""), fx.get("n_points", 0),
               fx.get("start", ""), fx.get("end", "")))


def _artifact_sizes() -> List[Dict]:
    """站点产物的真实体积（字节数现算，gzip 用 level 9 估）。"""
    out = []
    for rel in ("docs/market.js", "docs/data.js", "docs/index.html"):
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            continue
        with open(path, "rb") as fh:
            raw = fh.read()
        out.append({
            "rel": rel,
            "raw": len(raw),
            "gz": len(gzip.compress(raw, 9)),
        })
    return out


def _kb(n: int) -> str:
    if n >= 1024 * 1024:
        return "%.1f MB" % (n / (1024.0 * 1024.0))
    return "%d KB" % (n // 1024)


def _row_artifact_sizes(rep: Dict) -> str:
    parts = ["`%s` %s（gzip %s）" % (a["rel"], _kb(a["raw"]), _kb(a["gz"]))
             for a in _artifact_sizes()]
    return "当前产物大小：" + "、".join(parts) + "。"


def _row_artifact_sizes_en(rep: Dict) -> str:
    parts = ["`%s` %s (%s gzipped)" % (a["rel"], _kb(a["raw"]), _kb(a["gz"]))
             for a in _artifact_sizes()]
    return "Current artifact sizes: " + "; ".join(parts) + "."


# 块标记：独立成段的内容
BLOCKS = {
    "README.md": {
        "win-a-table": _block_win_a,
        "win-b-table": _block_win_b,
        "universe-table": _block_universe_table,
        "conclusion": _block_conclusion,
        "sweep": _block_sweep,
        "validate-output": _block_validate_output,
        "headline-en": _block_headline_en,
    },
    "README.en.md": {
        "win-a-table": _block_win_a_en,
        "win-b-table": _block_win_b_en,
        "conclusion": _block_conclusion_en,
        "methodology": _block_methodology_en,
    },
    "docs/POST_zh.md": {
        "post-conclusion": _block_post_conclusion,
        "post-prose": _block_post_prose,
        "post-bad": _block_post_bad,
        "post-property": _block_post_property,
    },
}

# 行标记：Markdown 表格内部的行
LINE_ROWS = {
    "README.md": {
        "tests-badge": _row_tests_badge,
        "fix-summary": _row_fix_summary,
        "fix-maxdd-row": _row_fix_maxdd,
        "fix-cagr-row": _row_fix_cagr,
        "one-number": _row_one_number,
        "one-number-en": _row_one_number_en,
        "bug-story": _row_bug_story,
        "split-points": _row_split_points,
        "gap-formula": _row_gap_formula,
        "window-a": _row_window_a,
        "window-b": _row_window_b,
        "window-a-en": _row_window_a_en,
        "window-b-en": _row_window_b_en,
        "limit-gold": _row_limit_gold,
        "limit-grid": _row_limit_grid,
        "limit-proxy": _row_limit_proxy,
        "limit-cash": _row_limit_cash,
        "limit-fx": _row_limit_fx,
        "limit-fx-start": _row_limit_fx_start,
        "artifact-sizes": _row_artifact_sizes,
        "artifact-sizes-en": _row_artifact_sizes_en,
    },
    "README.en.md": {
        "tests-badge": _row_tests_badge,
        "limit-fx-en": _row_limit_fx_en,
    },
    "docs/POST_zh.md": {
        "post-cagr-row": _row_post_cagr,
        "post-maxdd-row": _row_post_maxdd,
        "post-fix-diff": _row_post_fix_diff,
        "post-fix-note": _block_post_fix_note,
    },
}

PATHS = {"README.md": README, "README.en.md": README_EN,
         "docs/POST_zh.md": POST, "docs/GROWTH.md": GROWTH,
         "docs/REDDIT_HN.md": os.path.join(ROOT, "docs", "REDDIT_HN.md")}

# 内联标记：句子**中间**的数字。
#
# 有些结论写在句子里（"面板里 26 条策略曲线"）。把整行变成生成行，
# 会把散文也拖进生成器 —— 每改一个措辞都要动代码。
# 内联标记只换数字，句子留在人手里：
#
#     面板里 <!-- vlab:n-strategies --> 条策略曲线
#
# 渲染后（HTML 注释不可见）："面板里 26 条策略曲线"。
#
# 标记里带着**上一次生成的值**（`<!-- vlab:n-strategies=26 -->`），
# 这样下一次才能精确地把旧值抠掉、换上新值：
# 只写"值 + 标记"的话，一旦有人手写了别的数字，
# 生成器就分不清哪个是它写的、哪个是人写的。
INLINE = {
    "README.md": {
        "n-strategies": _n_strategies,
        "test-count": _test_count,
        "test-breakdown": _row_test_breakdown_zh,
        "demo-seconds": _demo_seconds,
        "kpi-count": _kpi_count,
    },
    "README.en.md": {
        "n-strategies": _n_strategies,
        "test-count": _test_count,
        "test-breakdown": _row_test_breakdown_en,
        "demo-seconds": _demo_seconds,
        "kpi-count": _kpi_count,
    },
    "docs/POST_zh.md": {
        "win-b-span": _win_b_span,
        "win-b-days": _win_b_days,
        "test-breakdown": _row_test_breakdown_post,
        "market-gzip-kb": _market_gzip_kb,
    },
    "docs/GROWTH.md": {
        "n-strategies": _n_strategies,
        "market-gzip-kb": _market_gzip_kb,
        "demo-seconds": _demo_seconds,
    },
}

# 复制粘贴稿里的数字（docs/REDDIT_HN.md 那种整段贴到别处的正文）。
#
# **为什么不能用内联标记**：代码围栏里的内容是原样显示的，
# HTML 注释会露出来 —— 读者看得见，粘到 Reddit 上更难看。
# 而标记一旦被丢掉（围栏内不写标记），数字就再也刷不到了：
# 它会悄悄冻在旧值上，等测试数变了，稿子里还写着旧数。
#
# 所以这里用**模式替换**：直接认出句子里的旧数字，换成现算值。
# 它不依赖"上一次生成的值"留在文件里 → 永远刷得到。
#
# 每条正则只抓**紧跟在关键词前的那个数**（前面不能再有数字），
# 免得把别的数字误伤。


def _claim_steve_maxdd(rep: Dict) -> str:
    """窗口 B 里 Steve 配置的最大回撤（不带 % 号，正文里自带 %）。"""
    return "%.2f" % (_metrics(rep, "B", "steve")["maxdd"] * 100.0)


def _claim_csi_maxdd(rep: Dict) -> str:
    """窗口 B 里纯沪深300 ETF 的最大回撤。"""
    return "%.2f" % (_metrics(rep, "B", "csi300")["maxdd"] * 100.0)


def _claim_spy_maxdd(rep: Dict) -> str:
    """窗口 B 里纯标普500 的最大回撤。"""
    return "%.2f" % (_metrics(rep, "B", "spy")["maxdd"] * 100.0)


def _claim_gap(rep: Dict) -> str:
    """窗口 B 里"少赚多少个百分点"（标普500 年化 − Steve 年化）。"""
    b_steve = _metrics(rep, "B", "steve")
    b_spy = _metrics(rep, "B", "spy")
    return "%.2f" % ((b_spy["cagr"] - b_steve["cagr"]) * 100.0)


def _claim_cagr_pair(rep: Dict, m) -> str:
    """成对出现的两个年化（Steve vs 标普500）—— 要一起换，整体重写。"""
    b_steve = _metrics(rep, "B", "steve")
    b_spy = _metrics(rep, "B", "spy")
    return "return (%.2f%% vs %.2f%%)" % (b_steve["cagr"] * 100.0,
                                          b_spy["cagr"] * 100.0)


CLAIM_PATTERNS = {
    "docs/REDDIT_HN.md": [
        (re.compile(r"(?<![\d.])(\d+) regression tests"), _test_count),
        (re.compile(r"(?<![\d.])(\d+) tests,"), _test_count),
        # 窗口 B 的结论数字（回撤 / 年化 / 代价）。
        # 以前这些是手抄的 —— 窗口右端动一天（2026-11-26 → 2026-11-27），
        # 稿子里的 "4.98% vs 10.41%" 就变成了旧数。
        # 测试会红，但"测试红"不等于"稿子对"：这里让稿子自己跟上数据。
        (re.compile(r"drawdown held to \*\*(-?\d+\.\d+)%\*\*"), _claim_steve_maxdd),
        (re.compile(r"(?<!\*)(-?\d+\.\d+)% max drawdown over an 18-year window"),
         _claim_steve_maxdd),
        (re.compile(r"\*\*(-?\d+\.\d+)%\*\* for the CSI 300 ETF"),
         _claim_csi_maxdd),
        (re.compile(r"versus (-?\d+\.\d+)% for the CSI 300 ETF"), _claim_csi_maxdd),
        (re.compile(r"\*\*(-?\d+\.\d+)%\*\* for the S&P 500"), _claim_spy_maxdd),
        (re.compile(r"and (-?\d+\.\d+)% for the S&P"), _claim_spy_maxdd),
        (re.compile(r"return \((-?\d+\.\d+)% vs (-?\d+\.\d+)%\)"), _claim_cagr_pair),
        (re.compile(r"(?<![\d.])(\d+\.\d+) percentage points of annual"),
         _claim_gap),
    ],
}


def _replace_claims(text: str, rel: str, rep: Dict) -> str:
    """把句子里的旧数字换成现算值（不依赖文件里的标记）。"""
    out = text
    for pattern, fn in CLAIM_PATTERNS.get(rel, []):
        if fn is _claim_cagr_pair:
            # 这一条要同时换两个数（年化是一对），所以整体重写整段。
            out = pattern.sub(lambda m: _claim_cagr_pair(rep, m), out)
            continue
        new = fn(rep)
        out = pattern.sub(
            lambda m: m.group(0).replace(m.group(1), new), out)
    return out

LINE_MARK_RE = re.compile(r"^(?P<indent>\s*)(?P<body>.*?)\s*"
                           r"<!-- vlab:(?P<name>[a-z0-9-]+) -->\s*$")

INLINE_RE = re.compile(r"<!-- vlab:(?P<name>[a-z0-9-]+)(?:=(?P<val>[^>]*))? -->")


# ---------------------------------------------------------------- engine

def _replace_block(text: str, name: str, body: str) -> str:
    start = "<!-- vlab:%s:start -->" % name
    end = "<!-- vlab:%s:end -->" % name
    i = text.find(start)
    j = text.find(end)
    if i < 0 or j < 0:
        raise SystemExit("找不到标记块 %s（start=%d end=%d）" % (name, i, j))
    if j < i:
        raise SystemExit("标记块 %s 的 end 出现在 start 之前" % name)
    head = text[:i].rstrip("\n")
    tail = text[j + len(end):].lstrip("\n")
    return (head + "\n\n" + start + "\n" + body + "\n\n" + end
            + "\n\n" + tail)


def _replace_rows(text: str, rel: str, rep: Dict) -> str:
    out = []
    for line in text.split("\n"):
        m = LINE_MARK_RE.match(line)
        if m and m.group("name") in LINE_ROWS.get(rel, {}):
            body = LINE_ROWS[rel][m.group("name")](rep)
            out.append("%s%s <!-- vlab:%s -->"
                       % (m.group("indent"), body, m.group("name")))
        else:
            out.append(line)
    return "\n".join(out)


def _replace_inline(text: str, rel: str, rep: Dict) -> str:
    """把句子里的内联标记换成真数字。

    标记带着上一次生成的值（``<!-- vlab:n-strategies=26 -->``），
    所以旧值能被**精确**抠掉再换新的；没有旧值（第一次跑）就直接写。
    这样跑第二遍、第三遍，数字都不会变成"26 26"。

    代码块里**不许**放标记（围栏内的内容是原样显示的，注释会露出来）。
    有人真放了 → 直接报错，并提示改用 ``CLAIM_PATTERNS`` 的模式替换 ——
    默默丢掉标记会让那个数字从此不再刷新（静默的谎）。
    """
    table = INLINE.get(rel, {})
    out: List[str] = []
    in_fence = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            continue
        out.append(_replace_inline_line(line, table, rep, not in_fence))
    return "\n".join(out)


def _replace_inline_line(line: str, table: Dict, rep: Dict,
                         keep_mark: bool) -> str:
    out: List[str] = []
    pos = 0
    for m in INLINE_RE.finditer(line):
        fn = table.get(m.group("name"))
        if fn is None:
            continue
        if not keep_mark:
            raise SystemExit(
                "代码围栏里不能放内联标记 <!-- vlab:%s -->："
                "围栏内容是原样显示的，注释会露出来（还会被粘到别处）。"
                "围栏里的数字请改用 CLAIM_PATTERNS 的模式替换。"
                % m.group("name"))
        val = fn(rep)
        seg = line[pos:m.start()]
        old = m.group("val")
        if old is not None and seg.endswith(old + " "):
            seg = seg[:-(len(old) + 1)]
        out.append(seg)
        out.append("%s <!-- vlab:%s=%s -->" % (val, m.group("name"), val))
        pos = m.end()
    out.append(line[pos:])
    return "".join(out)


def render(rep: Dict, rel: str) -> str:
    path = PATHS[rel]
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    text = _replace_rows(text, rel, rep)
    for name, fn in BLOCKS.get(rel, {}).items():
        text = _replace_block(text, name, fn(rep))
    text = _replace_inline(text, rel, rep)
    text = _replace_claims(text, rel, rep)
    return text


def main(argv: List[str]) -> int:
    check = "--check" in argv
    if not os.path.exists(REPORT_PATH):
        print("✗ 找不到 %s（先跑 python3 -m vlab report）" % REPORT_PATH)
        return 1
    with open(REPORT_PATH, encoding="utf-8") as fh:
        rep = json.load(fh)

    bad = []
    for rel in PATHS:
        want = render(rep, rel)
        with open(PATHS[rel], encoding="utf-8") as fh:
            have = fh.read()
        if want == have:
            continue
        if check:
            bad.append(rel)
        else:
            with open(PATHS[rel], "w", encoding="utf-8") as fh:
                fh.write(want)
            print("↻ 已更新 %s" % rel)

    if check:
        if bad:
            print("✗ 以下文档的回测数字与 docs/report.json 对不上：%s"
                  % ", ".join(bad))
            print("  跑 `python3 scripts/sync_readme.py` 重新生成。")
            return 1
        print("✓ 文档里的回测数字与 docs/report.json 一致")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
