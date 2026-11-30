# -*- coding: utf-8 -*-
"""资产 / Assets —— 资产档案、金融产品定义、资产分类。

三个概念**不合并**：:class:`FinancialInstrument` 是"沪深300 ETF 这个产品"，
:class:`Asset` 是"我持有的这一份"，:class:`Holding` 是"我持有多少"。
"""
from __future__ import annotations

from .models import (
    VALUATION_MANUAL,
    VALUATION_MARKET,
    VALUATION_METHODS,
    VALUATION_MODEL,
    Asset,
    AssetCategory,
    FinancialInstrument,
)

__all__ = [
    "Asset",
    "AssetCategory",
    "FinancialInstrument",
    "VALUATION_MANUAL",
    "VALUATION_MARKET",
    "VALUATION_MODEL",
    "VALUATION_METHODS",
]
