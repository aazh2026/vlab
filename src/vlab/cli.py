# -*- coding: utf-8 -*-
"""vlab 命令行入口 / CLI.

::

    python3 -m vlab fetch          # 抓取并缓存行情数据
    python3 -m vlab doctor         # 数据体检：把缓存里的脏点一次找出来
    python3 -m vlab report         # 生成回测报告 JSON
    python3 -m vlab land           # 把行情落进数据库（逐行带来源标记）
    python3 -m vlab serve          # 启动本地面板
    python3 -m vlab test           # 跑回归测试
    python3 -m vlab compare        # 命令行输出策略对比表
"""
from __future__ import annotations

import argparse
import os
import sys

DISCLAIMER_TEXT = (
    "免责声明：本工具所有结果均为基于历史数据的回测，不预示未来收益，"
    "不构成任何投资建议、要约或推荐。投资有风险，决策需自负。")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DATA_DIR = os.path.join(ROOT, "data")
RESULTS_DIR = os.path.join(ROOT, "results")
WEB_DIR = os.path.join(HERE, "web")


def _ensure(path):
    os.makedirs(path, exist_ok=True)
    return path


# --------------------------------------------------------------------------
def cmd_fetch(args):
    """抓取全部标的的日线数据并缓存。"""
    from .datasource import fetch_with_outcome
    from .engine import UNIVERSE

    _ensure(DATA_DIR)
    codes = list(args.codes) if args.codes else [c for c, *_ in UNIVERSE]
    codes += ["ixsh000300", "ixsh000922", "ixsh000015", "ixsh000905"]
    ok, fail = 0, 0
    refused = 0
    # 汇率必须一起抓 —— data/ 不入库，CI 上没有缓存就没有换算，
    # 美元价会被静默当成人民币（那正是 BUG-5）。
    try:
        from .datasource import fetch_fx
        fx = fetch_fx(DATA_DIR, force=args.force)
        if fx:
            print(f"  ✓ {'fx_usdcny':14} n={len(fx):6}  "
                  f"{fx[0]['d']} -> {fx[-1]['d']}")
            ok += 1
        else:
            print(f"  ✗ {'fx_usdcny':14} 抓取失败（美元资产将不做汇率换算）")
            fail += 1
    except Exception as e:
        print(f"  ✗ {'fx_usdcny':14} 抓取失败：{e}")
        fail += 1
    for c in dict.fromkeys(codes):
        rows, outcome = fetch_with_outcome(c, DATA_DIR, force=args.force)
        if outcome.refused:
            # 拒绝合并不是"抓到了"，是"没让坏数据进缓存" —— 必须说清楚。
            print(f"  ⚠ {c:14} 缓存未更新：{outcome.detail}")
            refused += 1
            if rows:
                print(f"    （沿用旧缓存 n={len(rows):6}  "
                      f"{rows[0]['d']} -> {rows[-1]['d']}）")
                ok += 1
            else:
                fail += 1
            continue
        if rows:
            extra = ""
            if outcome.reason == "merged":
                extra = f"  （并入 {outcome.added} 天）"
            elif outcome.reason == "unchanged":
                extra = "  （没有新日子，缓存原样保留）"
            print(f"  ✓ {c:14} n={len(rows):6}  {rows[0]['d']} -> {rows[-1]['d']}{extra}")
            ok += 1
        else:
            print(f"  ✗ {c:14} 抓取失败")
            fail += 1
    print(f"\n完成：成功 {ok}，失败 {fail}。数据目录：{DATA_DIR}")
    if refused:
        print("\n⚠ 有 %d 个标的的缓存**没有被更新**（详见上面的原因）。" % refused)
        print("  旧历史原样保留 —— 这比让一批坏数据覆盖长历史强，")
        print("  但数据是旧的，出结论前先看一眼上面的原因。")
    if fail:
        print("\n⚠ 缓存是残缺的：缺一个标的，它的目标权重会变成现金，")
        print("  报告的数字会和完整资产池不同，而且不会报错。")
        print("  补齐之前别拿这份缓存出结论（重跑本命令即可续抓）。")
    return 0 if fail == 0 else 1


# --------------------------------------------------------------------------
def cmd_report(args):
    """生成回测报告 JSON。"""
    from .engine import UNIVERSE, load_series
    from .report import build_report, save

    _ensure(RESULTS_DIR)
    fx_status = {}
    series = load_series(data_dir=DATA_DIR, fx_status=fx_status)
    if not series:
        print("没有可用数据，请先运行：python3 -m vlab fetch", file=sys.stderr)
        return 1
    rep = build_report(series, cash0=args.cash, data_dir=DATA_DIR,
                       fx_status=fx_status,
                       pit_series=load_series(data_dir=DATA_DIR,
                                              semantics="point_in_time"))
    out = save(rep, os.path.join(RESULTS_DIR, "report.json"))
    print(f"报告已生成：{out}")
    # 缓存残缺 = 数字变了但没人知道。这里必须吵。
    miss = rep.get("missing_assets") or []
    if miss:
        print(f"\n⚠ 有 {len(miss)} 个标的没有可用行情"
              f"（资产池 {len(UNIVERSE)} 个）：")
        for u in miss:
            print(f"  ✗ {u.get('code'):12} {u.get('name', '')} — "
                  f"{u.get('reason_zh') or u.get('reason')}")
        print("  它们的目标权重会变成现金 —— 这份报告的数字和完整资产池不同。")
        print("  先跑 `python3 -m vlab fetch` 补齐，再拿它出结论。")
    for wk, w in rep["windows"].items():
        print(f"\n=== 窗口 {wk}: {w['label']}  {w['start']} ~ {w['end']} ({w['days']}日) ===")
        for k, s in sorted(w["strategies"].items(),
                           key=lambda x: -x[1]["metrics"]["cagr"]):
            m = s["metrics"]
            print(f"  {s['label']:24} 年化{m['cagr']*100:6.2f}%  "
                  f"回撤{m['maxdd']*100:7.2f}%  夏普{m['sharpe']:5.2f}  "
                  f"期末{s['final_eq']:>12,.0f}")
    return 0


# --------------------------------------------------------------------------
def cmd_land(args):
    """把引擎实际用的行情落进数据库（每一行都带来源标记）。"""
    from . import engine
    from .application.market_data import land_engine_series
    from .infrastructure.database.connection import Database

    series = engine.load_series(data_dir=DATA_DIR, semantics=args.semantics)
    if not series:
        print("没有可用数据，请先运行：python3 -m vlab fetch", file=sys.stderr)
        return 1
    # 代理段是从哪儿接上去的 —— 引擎说了算，这里只是把它的判定拿过来。
    candidates = engine.proxy_facts(DATA_DIR).get("candidates") or []
    lineage = engine.asset_lineage(series, candidates)
    with Database(args.db) as db:
        db.migrate()
        summary = land_engine_series(
            db, series, lineage,
            currencies=engine.ASSET_CURRENCY,
        )
    print(f"落地口径：{args.semantics}   数据库：{args.db}")
    print(f"{'标的':<12}{'报价':>8}{'真实':>9}{'代理':>8}{'合成':>8}")
    for code in sorted(summary["symbols"]):
        c = summary["symbols"][code]["provenance_counts"]
        print(f"{code:<12}{summary['symbols'][code]['quotes']:>8}"
              f"{c.get('actual', 0):>9}{c.get('proxy', 0):>8}"
              f"{c.get('synthetic', 0):>8}")
    print(f"\n共 {summary['n_symbols']} 个标的、{summary['n_quotes']} 条报价。")
    by = summary["by_provenance"]
    print("来源分布：" + "、".join(
        "%s %d 条" % (k, v) for k, v in sorted(by.items())))
    if by.get("proxy"):
        print("\n⚠ 代理行已经落进库里了 —— 它们不是交易所报价，是事后校准出来的。")
        print("  查库时按 provenance 过滤，别把它们当真实行情用。")
    return 0


# --------------------------------------------------------------------------
def cmd_serve(args):
    """启动本地面板服务。"""
    sys.path.insert(0, os.path.dirname(HERE))
    from vlab.web.server import serve
    serve(port=args.port, data_dir=DATA_DIR, web_dir=WEB_DIR,
          host=args.host, cache_path=os.path.join(RESULTS_DIR, "report.json"),
          db_path=getattr(args, "db", "vlab.db"))
    return 0


# --------------------------------------------------------------------------
def cmd_doctor(args):
    """数据体检：把缓存里的脏点一次找出来。

    体检与回测入口校验用的是同一套判定，所以"体检说没问题"就意味着
    回测不会在门口炸掉。退出码：裁不掉的问题 → 1；``--strict`` 时
    任何问题都算失败。
    """
    import json as _json
    from .infrastructure.market_data.doctor import scan_cache

    if not os.path.isdir(DATA_DIR):
        print("找不到数据目录：%s（先跑 python3 -m vlab fetch）" % DATA_DIR,
              file=sys.stderr)
        return 1
    report = scan_cache(DATA_DIR)
    if args.json:
        print(_json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for item in report["files"]:
            mark = {"pass": "✓", "warn": "⚠", "fail": "✗"}[item["status"]]
            line = "  %s %-22s n=%-6d 可用=%-6d" % (
                mark, item["asset"], item["n_rows"], item["n_usable"])
            if item["n_dropped"]:
                line += " 引擎会裁掉 %d 天（从 %s 起）" % (
                    item["n_dropped"], item["dropped_from"])
            print(line)
            if item.get("error"):
                print("      %s" % item["error"])
            for issue in item["issues"][:5]:
                print("      · [%s] %s %s —— %s" % (
                    issue["kind"], issue["asset"], issue["date"] or "",
                    issue["detail"]))
            if len(item["issues"]) > 5:
                print("      · …还有 %d 处" % (len(item["issues"]) - 5))
        print("")
        print("体检：%d 个文件，%d 个有问题（可裁掉 %d 处，裁不掉 %d 处）"
              % (report["n_files"], report["n_files_with_issues"],
                 report["n_issues"] - report["n_blocking"],
                 report["n_blocking"]))
        if report["n_blocking"]:
            print("⚠ 有 %d 处是**裁不掉**的问题 —— 回测会在入口就报错，"
                  "先修缓存再出结论。" % report["n_blocking"])
        elif report["n_issues"]:
            print("⚠ 脏点都落在引擎本来就会裁掉的那一段里 —— "
                  "回测不受影响，但这段历史没有进入计算。")
        else:
            print("✓ 缓存干净。")
    if report["n_blocking"]:
        return 1
    if args.strict and report["n_issues"]:
        return 1
    return 0


# --------------------------------------------------------------------------
def _tests_dir():
    """Locate the regression suite.

    The package ships under ``src/vlab`` in the source tree and under
    ``libexec/vlab`` in a Homebrew install, so the suite is not always two
    levels above the package. Probe the plausible locations instead of
    assuming one layout.
    """
    for candidate in (os.path.join(ROOT, "tests"),
                      os.path.join(HERE, "tests"),
                      os.path.join(os.path.dirname(HERE), "tests")):
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(ROOT, "tests")


def cmd_test(args):
    """跑回归测试。"""
    import unittest
    tests_dir = _tests_dir()
    loader = unittest.TestLoader()
    suite = loader.discover(tests_dir, top_level_dir=tests_dir)
    runner = unittest.TextTestRunner(verbosity=2)
    return 0 if runner.run(suite).wasSuccessful() else 1


# --------------------------------------------------------------------------
def cmd_compare(args):
    """命令行输出策略对比表（读取已有报告）。"""
    import json
    path = os.path.join(RESULTS_DIR, "report.json")
    if not os.path.exists(path):
        print("找不到报告，请先运行：python3 -m vlab report", file=sys.stderr)
        return 1
    with open(path, encoding="utf-8") as f:
        rep = json.load(f)
    for wk in args.windows:
        w = rep["windows"].get(wk)
        if not w:
            continue
        print(f"\n=== {w['label']}  {w['start']} ~ {w['end']} ===")
        print(f"{'策略':<24}{'年化':>8}{'回撤':>9}{'夏普':>7}{'Calmar':>8}{'期末':>14}")
        for k, s in sorted(w["strategies"].items(),
                           key=lambda x: -x[1]["metrics"]["cagr"]):
            m = s["metrics"]
            print(f"{s['label']:<24}{m['cagr']*100:>7.2f}%{m['maxdd']*100:>8.2f}%"
                  f"{m['sharpe']:>7.2f}{m['calmar']:>8.2f}{s['final_eq']:>14,.0f}")
    print("\n" + rep.get("disclaimer_zh", ""))
    return 0


# --------------------------------------------------------------------------
def cmd_validate(args):
    """用用户自己的策略文件做有效性检验。

    策略文件需定义 ``weights_fn(date, mat, dates, index) -> StrategyDecision``。

    决策契约（Phase 5b）：返回
    :class:`vlab.core.decision.StrategyDecision` —— ``hold()``（不动）/
    ``rebalance({...})``（调到目标权重）/ ``liquidate()``（清仓）。
    旧的"直接返回权重字典"写法仍被接受一个版本（打 FutureWarning），
    但 ``None`` 不再被接受（它同时可能是"还没想好"和"忘了写 return"）。
    """
    import importlib.util
    from . import engine, validate as V

    path = os.path.abspath(args.strategy)
    if not os.path.exists(path):
        print("找不到策略文件：%s" % path, file=sys.stderr)
        return 1

    spec = importlib.util.spec_from_file_location("vlab_user_strategy", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        print("策略文件加载失败：%s" % e, file=sys.stderr)
        return 1

    fn = getattr(mod, "weights_fn", None)
    if fn is None:
        print("策略文件必须定义 weights_fn(date, mat, dates, index)", file=sys.stderr)
        return 1

    series = engine.load_series()
    if not series:
        print("没有本地数据，请先运行：python3 -m vlab fetch", file=sys.stderr)
        return 1
    dates = engine.trading_dates(series)
    mat = engine.align(series, dates)

    from . import windows as W
    win_bounds = {}
    for k in (args.windows or ["A", "B"]):
        if k in W.WINDOWS:
            win_bounds[k] = W.window_bounds(k, dates)

    rep = V.evaluate(fn, mat, dates, split_ratio=args.split, windows=win_bounds)
    print("\n" + V.format_report(rep))
    print("\n" + DISCLAIMER_TEXT)
    return 0


def _print_metrics(label, m):
    from . import validate as V
    print(V.metrics_line(label, m))


# --------------------------------------------------------------------------
def main(argv=None):
    p = argparse.ArgumentParser(
        prog="vlab",
        description="vlab — 本地优先的资产配置回测实验室（Python 侧零第三方运行时依赖）",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    pf = sub.add_parser("fetch", help="抓取并缓存行情数据")
    pf.add_argument("--codes", nargs="*", help="只抓指定标的")
    pf.add_argument("--force", action="store_true", help="忽略缓存强制重抓")
    pf.set_defaults(func=cmd_fetch)

    pr = sub.add_parser("report", help="生成回测报告")
    pr.add_argument("--cash", type=float, default=1_000_000.0, help="初始本金")
    pr.set_defaults(func=cmd_report)

    ps = sub.add_parser("serve", help="启动本地面板")
    ps.add_argument("--port", type=int, default=8765)
    # Phase 6 安全修复：默认只监听本机。要放开必须显式 --host 0.0.0.0，
    # 服务端的启动横幅会明确提示这一点（见 docs/decisions/ADR-007）。
    ps.add_argument("--host", default="127.0.0.1",
                    help="监听地址，默认 127.0.0.1（只有本机能访问）")
    ps.add_argument("--db", default="vlab.db", help="账本数据库文件，默认 vlab.db")
    ps.set_defaults(func=cmd_serve)

    pl = sub.add_parser("land", help="把行情落进数据库（逐行带来源标记）")
    pl.add_argument("--db", default="vlab.db", help="数据库文件，默认 vlab.db")
    pl.add_argument("--semantics", default="reconstructed",
                    choices=["investable", "reconstructed", "point_in_time"],
                    help="数据可用性口径，默认 reconstructed（含代理拼接段）")
    pl.set_defaults(func=cmd_land)

    pdc = sub.add_parser("doctor", help="数据体检：把缓存里的脏点一次找出来")
    pdc.add_argument("--json", action="store_true", help="输出 JSON")
    pdc.add_argument("--strict", action="store_true",
                     help="任何问题都算失败（默认只拦裁不掉的问题）")
    pdc.set_defaults(func=cmd_doctor)

    pt = sub.add_parser("test", help="跑回归测试")
    pt.set_defaults(func=cmd_test)

    pc = sub.add_parser("compare", help="命令行输出策略对比表")
    pc.add_argument("--windows", nargs="*", default=["A", "B"])
    pc.set_defaults(func=cmd_compare)

    pv = sub.add_parser("validate", help="用自定义策略做有效性检验（样本内/样本外）")
    pv.add_argument("strategy",
                    help="策略文件路径，需定义 weights_fn(date, mat, dates, index)"
                         "（返回 StrategyDecision：hold/rebalance/liquidate）")
    pv.add_argument("--split", type=float, default=0.7, help="样本内占比，默认 0.7")
    pv.add_argument("--windows", nargs="*", default=["A", "B"])
    pv.set_defaults(func=cmd_validate)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
