#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 node 对拍用的 fixture / Build the parity fixture for the node check.

产出 ``tests/fixtures/parity.json``，内容包含：

* ``market``      —— 与 ``build_site.py`` 导出的 ``market.js`` **完全同构**的
  行情矩阵（同一份 processed series、同一套稀疏编码）。
* ``processed``   —— processed series 的稀疏抽样，供 node 校验对齐结果。
* ``cases``       —— 若干组权重 + 参数，以及 Python 引擎跑出的**参考结果**。

``scripts/parity_check.js`` 读这个 fixture，用 ``sandbox.js`` 重跑并逐项断言。
两者共用 ``_market_payload``，因此"站点导出的数据"与"对拍校验的数据"
**不可能分叉** —— 这是本对拍能成立的前提。

用法::

    python3 scripts/parity_fixture.py              # 从本地行情缓存生成
    python3 scripts/parity_fixture.py --from-docs  # 从已提交的 docs/market.js 生成

``--from-docs``
    CI 专用。CI 上没有本地行情缓存（``data/`` 不入库），
    但站点产物 ``docs/market.js`` 是入库的 —— 因此对拍校验的
    正是"真正上线的那份数据"，比用本地缓存更有说服力。
"""
from __future__ import annotations

import json
import os
import sys
from typing import Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
DATA_DIR = os.path.join(ROOT, "data")
DOCS_DIR = os.path.join(ROOT, "docs")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "parity.json")

sys.path.insert(0, SRC)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

#: 对拍用例：(名称, 窗口, 调仓频率, 权重, cash_apy, split_ratio)
CASES = [
    ("Steve 默认配置 / 窗口A / 月度", "A", "monthly", {
        "sh511990": 0.15, "sh511010": 0.20, "sh512890": 0.25,
        "usXLF.OQ": 0.05, "sh510300": 0.15, "sh513100": 0.05,
        "sh518880": 0.10, "usUUP.OQ": 0.05,
    }, 0.0, 0.7),
    ("双资产 50/50 / 窗口A / 月度", "A", "monthly", {
        "sh510300": 0.5, "sh518880": 0.5,
    }, 0.0, 0.7),
    ("超额权重 0.8+0.8 / 窗口A / 月度", "A", "monthly", {
        "sh510300": 0.8, "sh518880": 0.8,
    }, 0.0, 0.7),
    ("权重不足 1（0.3+0.2）→ 现金 0.5", "A", "monthly", {
        "sh510300": 0.3, "sh518880": 0.2,
    }, 0.0, 0.7),
    ("现金计息 1.8% / 窗口A / 月度", "A", "monthly", {
        "sh511990": 0.15, "sh511010": 0.20, "sh512890": 0.25,
        "usXLF.OQ": 0.05, "sh510300": 0.15, "sh513100": 0.05,
        "sh518880": 0.10, "usUUP.OQ": 0.05,
    }, 0.018, 0.7),
    # 上面那个用例初始现金权重是 0（权重刚好加总到 1），利息只来自
    # "调仓那天有标的无价"留下的零头（实测约 979 元）—— 太轻了。
    # 这个用例把 **50% 的钱真正闲置**并计息：利息是一笔大钱，
    # 日频复利、扣费顺序、年末结算任何一处对不上都会立刻炸出来。
    ("闲置现金 50% 计息 1.8% / 窗口A / 月度", "A", "monthly", {
        "sh510300": 0.3, "sh518880": 0.2,
    }, 0.018, 0.7),
    ("窗口B 指数代理 / 月度", "B", "monthly", {
        "ixsh000922": 0.30, "ixsh000300": 0.20, "sh512890": 0.20,
        "sh518880": 0.15, "usUUP.OQ": 0.15,
    }, 0.0, 0.7),
    ("季度调仓 / 窗口A", "A", "quarterly", {
        "sh510300": 0.4, "sh518880": 0.3, "sh511010": 0.3,
    }, 0.0, 0.7),
    ("年度调仓 / 窗口A", "A", "yearly", {
        "sh510300": 0.4, "sh518880": 0.3, "sh511010": 0.3,
    }, 0.0, 0.7),
    ("买入持有 / 窗口A", "A", "hold", {
        "sh510300": 0.4, "sh518880": 0.3, "sh511010": 0.3,
    }, 0.0, 0.7),
    ("高成本 50bps+30bps / 窗口A", "A", "monthly", {
        "sh510300": 0.5, "sh518880": 0.5,
    }, 0.0, 0.5),
]


def _analyze(SB, mat, dates, window, rebal, weights, cash_apy, split_ratio):
    """在**已给定的** mat 上跑一次参考回测。

    不能直接用 ``sandbox.analyze_weights`` —— 它会去读 ``data/`` 缓存，
    而 ``--from-docs`` 模式下没有缓存（CI 上 data/ 不入库）。
    这里复刻 ``sandbox.analyze_weights`` 的流程，但把数据源换成
    调用方传入的 ``mat``。
    """
    from vlab import validate, windows as W
    from vlab.engine import backtest, const_weights

    if window not in W.WINDOWS:
        window = W.DEFAULT_WINDOW
    D, M_ = W.slice_window(list(dates), mat, window)
    if len(D) < 30:
        return {"error": f"window {window} has too few trading days ({len(D)})"}

    clean = {}
    for c, v in (weights or {}).items():
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if fv > 0 and c in M_:
            clean[c] = fv
    if not clean:
        return {"error": "no valid positive weights"}

    requested_total = sum(clean.values())
    scaled = requested_total > 1.0

    not_listed = [c for c in clean
                  if M_[c][0] is None or M_[c][0] <= 0]
    investable_total = sum(v for c, v in clean.items() if c not in not_listed)
    cash_weight = max(0.0, 1.0 - (investable_total if not scaled
                                   else min(investable_total, 1.0)))

    fn = const_weights(clean)
    rd = SB._rebal_dates(rebal, D, calendar=list(dates))
    bt = {"start_cash": 1_000_000.0,
          "fee_bps": SB.engine.DEFAULT_FEE_BPS,
          "slip_bps": SB.engine.DEFAULT_SLIP_BPS,
          "rebal_dates": rd,
          "cash_apy": cash_apy,
          "calendar": list(dates)}

    res = backtest(fn, M_, D, **bt)
    curve = res["curve"]

    out = {
        "ok": True,
        "window": window,
        "window_label": W.window_label(window),
        "rebal": rebal,
        "weights": clean,
        "requested_total": requested_total,
        "scaled_to_one": scaled,
        "not_listed": not_listed,
        "cash_weight": cash_weight,
        "investable_total": investable_total,
        "metrics": SB._metrics_of(curve),
        "curve": SB._pack_curve(curve),
        "trade_count": len(res["trades"]),
        "fee_bps": bt["fee_bps"],
        "slip_bps": bt["slip_bps"],
        "cash_apy": cash_apy,
        "interest_earned": res.get("interest_earned", 0.0),
    }

    try:
        ho = validate.holdout(fn, M_, D, split_ratio=split_ratio, **bt)
        if ho:
            out["holdout"] = {
                "split_date": ho.get("split_date"),
                "n_is": ho.get("n_is"),
                "n_oos": ho.get("n_oos"),
                "is": ho.get("is", {}),
                "oos": ho.get("oos", {}),
                "degradation": ho.get("degradation", {}),
            }
    except Exception as exc:
        out["holdout_error"] = str(exc)

    return out


def _market_from_docs() -> Dict:
    """从已提交的 ``docs/market.js`` 读回行情矩阵。

    ``market.js`` 的格式是 ``window.VLAB_MARKET = {...};``，
    这里只取 JSON 部分。用它重建**稀疏**的 ``{date: price}`` 序列，
    供 Python 端重新对齐与回测 —— 于是 Python 与 JS 跑的是
    **同一份价格**，对拍才有意义。
    """
    p = os.path.join(DOCS_DIR, "market.js")
    if not os.path.exists(p):
        print(f"! 缺少 {p}")
        return {}
    txt = open(p, encoding="utf-8").read()
    try:
        payload = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
    except (ValueError, IndexError) as e:
        print("! docs/market.js 解析失败：", e)
        return {}
    dates = payload.get("dates", [])
    series: Dict[str, List[tuple]] = {}
    for code, a in payload.get("assets", {}).items():
        series[code] = [(dates[i], px) for i, px in zip(a.get("i", []),
                                                       a.get("p", []))]
    return series


def _market_payload_from_series(series: Dict[str, List[tuple]]) -> Dict:
    """与 ``build_site._market_payload`` 同构的打包。

    刻意**不复用** build_site 的函数：``--from-docs`` 模式下
    我们读的是**已提交的那份** market.js，必须保证重新打出来的
    结构与它一致 —— 若不一致，对拍就会校验一份不同的数据。
    """
    all_dates = sorted({d for rows in series.values() for d, _ in rows})
    idx_of = {d: i for i, d in enumerate(all_dates)}
    assets: Dict[str, Dict[str, List]] = {}
    for code, rows in series.items():
        assets[code] = {
            "i": [idx_of[d] for d, _ in rows],
            "p": [px for _, px in rows],
        }
    return {"dates": all_dates, "assets": assets,
            "meta": {"generated_at": None, "note": "parity fixture"}}


def main() -> int:
    from vlab import sandbox as SB
    from vlab.engine import align, trading_dates
    from vlab import windows as W

    from_docs = "--from-docs" in sys.argv

    if from_docs:
        # --- CI 模式：用已提交的 docs/market.js ---
        series = _market_from_docs()
        if not series:
            print("! 无法从 docs/market.js 重建行情矩阵")
            return 1
        market = _market_payload_from_series(series)
    else:
        # --- 本地模式：用本地行情缓存 ---
        from vlab.engine import load_series
        # 关键：与 build_site.py 用**同一个**打包函数，
        # 保证"站点导出的数据"与"对拍校验的数据"不可能分叉。
        from build_site import _market_payload

        if not os.path.isdir(DATA_DIR) or not os.listdir(DATA_DIR):
            print("! 没有本地行情数据，请先运行：PYTHONPATH=src python3 -m vlab fetch")
            return 1
        series = load_series(data_dir=DATA_DIR)
        if not series:
            print("! 无可用数据")
            return 1
        market = _market_payload(series)

    # --- Python 端跑一遍参考结果 ---
    # 注意：这里**直接用 series 重建 mat**，而不是调用
    # sandbox.analyze_weights（它会自己去读 data/ 缓存）。
    # --from-docs 模式下没有 data/ 缓存，必须走这条路径。
    dates = trading_dates(series)
    mat = align(series, dates)

    cases = []
    for (name, window, rebal, weights, cash_apy, split_ratio) in CASES:
        res = _analyze(SB, mat, dates, window, rebal, weights,
                       cash_apy, split_ratio)
        if "error" in res:
            print(f"! 用例「{name}」失败：{res['error']}")
            return 1
        cases.append({
            "name": name,
            "window": window,
            "rebal": rebal,
            "weights": weights,
            "cash0": 1_000_000.0,
            "fee_bps": SB.engine.DEFAULT_FEE_BPS,
            "slip_bps": SB.engine.DEFAULT_SLIP_BPS,
            "split_ratio": split_ratio,
            "cash_apy": cash_apy,
            "expected": res,
        })
        m = res["metrics"]
        print(f"  · {name}: cagr={m['cagr']*100:.2f}% maxdd={m['maxdd']*100:.2f}% "
              f"sharpe={m['sharpe']:.3f} trades={res['trade_count']}")

    # processed series 的稀疏抽样（每个资产取若干个点）
    processed = []
    for code, rows in sorted(series.items()):
        idx_of = {d: i for i, d in enumerate(market["dates"])}
        pts = []
        step = max(1, len(rows) // 7)
        for d, px in rows[::step]:
            pts.append([idx_of[d], px])
        if rows:
            pts.append([idx_of[rows[-1][0]], rows[-1][1]])
        processed.append([code, pts])

    payload = {
        "generated_at": None,
        "source": "docs/market.js" if from_docs else "data/ cache",
        "market": market,
        "expected_dates_length": len(market["dates"]),
        "processed": processed,
        "cases": cases,
    }

    os.makedirs(os.path.dirname(FIXTURE), exist_ok=True)
    with open(FIXTURE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    size = os.path.getsize(FIXTURE) / 1024
    print(f"✓ fixture 已生成：{FIXTURE}  ({size:.0f} KB, {len(cases)} 个用例, "
          f"数据源={payload['source']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
