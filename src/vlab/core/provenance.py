# -*- coding: utf-8 -*-
"""数据来源与质量状态 / Provenance and quality status.

为什么要"逐行"记来源
--------------------
现有项目只在**按资产**层面记录代理与合成数据
（``report["proxy"]`` 与 ``universe_table.notes``）。
但 ``proxy.py`` 的 ``stitch()`` 把代理序列拼进 ETF 之后，行级标记就丢了 ——
磁盘上的行情文件连 provider、获取时间都没有。

"这个价格是交易所的，还是我拿指数拼出来的"必须能逐条回答，
否则整套"数据质量披露"的叙事在行级别上是空的。

取值
----
``provenance``
    ``actual``         交易所/官方原始数据
    ``proxy``          用另一条序列代理出来的（上市前历史等）
    ``synthetic``      按模型合成的（货币基金净值、全收益近似）
    ``user_entered``   用户手工录入
    ``imported``       从 CSV 导入（来源可能是券商导出）

``quality_status``
    ``OK``             可直接使用
    ``STALE``          超出新鲜度阈值，仍可用但要提示
    ``SUSPECT``        数值可疑（如单日跳变超阈值），需人工确认
    ``QUARANTINED``    已隔离，不参与计算
"""
from __future__ import annotations

__all__ = [
    "PROVENANCE_ACTUAL",
    "PROVENANCE_PROXY",
    "PROVENANCE_SYNTHETIC",
    "PROVENANCE_USER_ENTERED",
    "PROVENANCE_IMPORTED",
    "PROVENANCE_ALL",
    "QUALITY_OK",
    "QUALITY_STALE",
    "QUALITY_SUSPECT",
    "QUALITY_QUARANTINED",
    "QUALITY_ALL",
    "PROVENANCE_LABELS_ZH",
    "PROVENANCE_LABELS_EN",
]

PROVENANCE_ACTUAL = "actual"
PROVENANCE_PROXY = "proxy"
PROVENANCE_SYNTHETIC = "synthetic"
PROVENANCE_USER_ENTERED = "user_entered"
PROVENANCE_IMPORTED = "imported"

PROVENANCE_ALL = (
    PROVENANCE_ACTUAL,
    PROVENANCE_PROXY,
    PROVENANCE_SYNTHETIC,
    PROVENANCE_USER_ENTERED,
    PROVENANCE_IMPORTED,
)

QUALITY_OK = "OK"
QUALITY_STALE = "STALE"
QUALITY_SUSPECT = "SUSPECT"
QUALITY_QUARANTINED = "QUARANTINED"

QUALITY_ALL = (QUALITY_OK, QUALITY_STALE, QUALITY_SUSPECT, QUALITY_QUARANTINED)

PROVENANCE_LABELS_ZH = {
    PROVENANCE_ACTUAL: "实际行情",
    PROVENANCE_PROXY: "代理拼接",
    PROVENANCE_SYNTHETIC: "模型合成",
    PROVENANCE_USER_ENTERED: "手工录入",
    PROVENANCE_IMPORTED: "导入数据",
}

PROVENANCE_LABELS_EN = {
    PROVENANCE_ACTUAL: "actual market data",
    PROVENANCE_PROXY: "proxy-stitched",
    PROVENANCE_SYNTHETIC: "model-synthesised",
    PROVENANCE_USER_ENTERED: "entered by hand",
    PROVENANCE_IMPORTED: "imported",
}
