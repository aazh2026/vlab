# -*- coding: utf-8 -*-
"""行情落地服务 / Market data landing service.

把"引擎真正算进回测的那一串价格"落进 ``market_quotes``，
每一行都带着来源标记：真实行情 / 模型合成 / 代理拼接。

这一层做什么
------------
* **写**：``QuoteLanding`` —— 一行一条报价，来源标记逐行写进 ``provenance``。
* **换格式**：把引擎的 ``[(日期, 价格), ...]`` 变成落地层要的行格式。

这一层不做什么
--------------
* 不改价、不补价、不裁价 —— 价格加工是引擎的活。
* 不判断行情好不好 —— 质量判断是 ``core.quality`` 的活。
* 不写 SQL —— 只用仓储（B8）。
* **不自己读缓存** —— 读缓存、算代理、决定哪段是拼上去的，都是引擎的活；
  这一层只接受"已经算好的那一串"和"每一行是从哪儿来的"。
  （引擎属于旧的研究线；新财富域要复用的是 ``core/``，不是它。）

单位：落的是**本位币**（人民币）。
------------------------------------------------------------
代理的校准与拼接都在本位币空间完成（尺度锚是人民币价之比），
所以引擎算出来的那一串本来就是人民币。落库落的是它 ——
库里的数字与报告里的数字**逐行相等**，中间没有第二次换算，
也就没有第二次口径。标的的原币由调用方告知，记在 ``instruments.currency``；
报价的单位记在 ``market_quotes.currency``，两件事不混。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.provenance import PROVENANCE_ACTUAL
from ..infrastructure.database.connection import Database
from ..infrastructure.market_data.landing import QuoteLanding

__all__ = [
    "land_engine_series",
    "series_to_rows",
]


def series_to_rows(series: Sequence[Tuple[str, float]]) -> List[Dict[str, Any]]:
    """把引擎的 ``[(日期, 价格), ...]`` 变成落地层要的 ``[{"d":…, "c":…}]``。

    只换格式，不改数：价格原样带过去（``Decimal`` 转换在落地层做）。
    """
    return [{"d": str(d), "c": px} for d, px in series]


def land_engine_series(
    database: Database,
    series: Dict[str, Sequence[Tuple[str, float]]],
    lineage: Optional[Dict[str, Sequence[Tuple[str, str]]]] = None,
    currencies: Optional[Dict[str, str]] = None,
    currency: str = "CNY",
    price_type: str = "close",
    provider_type: str = "market_data",
    replace: bool = True,
) -> Dict[str, Any]:
    """把引擎算好的价格落进库，返回一份落库摘要。

    ``series``
        引擎算好的那一串：``{标的: [(日期, 价格), ...]}``。
    ``lineage``
        每一行是从哪儿来的：``{标的: [(日期, 来源标记), ...]}``。
        没给的标的按 ``actual`` 落 —— 但那是**调用方说它就是真实行情**，
        不是我们替它判断的。代理段和合成段请一定给出来。
    ``currencies``
        标的的**原币**（``{"usQQQ.OQ": "USD"}``）。只写进 ``instruments``，
        不影响报价的单位 —— 报价的单位是 ``currency``（本位币）。
    ``replace``
        整段替换（默认）。行情是派生数据，留着上一代的残留行会让
        "库里"和"报告里"对不上。

    标的、来源、报价在**同一个事务**里落：一次被拒的落地不会在库里
    留下半个标的（这一层**不**在自己的事务外先建标的）。

    返回的摘要里有：落了多少条报价、每种来源各多少条、每个标的落了什么。
    """
    landing = QuoteLanding(database)
    by_provenance: Dict[str, int] = {}
    symbols: Dict[str, Any] = {}
    n_quotes = 0
    n_rows = 0

    for code in sorted(series):
        rows_in = series.get(code) or []
        if not rows_in:
            continue
        row_provenance = {
            str(d): prov
            for d, prov in ((lineage or {}).get(code) or [])
        }
        native = (currencies or {}).get(code)
        result = landing.land(
            code,
            series_to_rows(rows_in),
            currency=currency,
            instrument_currency=native or currency,
            price_type=price_type,
            provider_type=provider_type,
            row_provenance=row_provenance or None,
            replace=replace,
        )
        for prov, n in (result.provenance_counts or {}).items():
            by_provenance[prov] = by_provenance.get(prov, 0) + n
        n_quotes += result.quotes
        n_rows += result.rows
        symbols[code] = {
            "instrument_id": result.instrument_id,
            "source_id": result.source_id,
            "rows": result.rows,
            "quotes": result.quotes,
            "skipped_no_price": result.skipped_no_price,
            "provenance_counts": result.provenance_counts or {},
            "detail": result.detail,
        }

    return {
        "n_symbols": len(symbols),
        "n_rows": n_rows,
        "n_quotes": n_quotes,
        "by_provenance": by_provenance,
        "n_actual": by_provenance.get(PROVENANCE_ACTUAL, 0),
        "symbols": symbols,
    }
