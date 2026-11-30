# -*- coding: utf-8 -*-
"""行情落地层 / Market data landing.

这一层是**唯一**允许碰行情缓存文件与行情数据库表的地方。

两块
----
* :mod:`.cache` —— JSON 缓存的原子写与覆盖闸（缓存永远不许变短）。
* :mod:`.landing` —— 把抓下来的日线落地成 ``market_quotes``，
  逐行打质量标签（OK / SUSPECT / QUARANTINED），坏行不删。
* :mod:`.doctor` —— 数据体检：把缓存里的脏点一次找出来。

上层（``application`` / ``domains``）不直接写行情表，也不直接改缓存文件。
"""
from __future__ import annotations

from .cache import (
    CacheOutcome,
    Coverage,
    coverage_of,
    merge_rows,
    read_cache,
    save_cache,
    seam_jump,
    write_json_atomic,
)
from .doctor import scan_cache, scan_file
from .landing import LandingResult, QuoteLanding, infer_market

__all__ = [
    "CacheOutcome",
    "Coverage",
    "LandingResult",
    "QuoteLanding",
    "coverage_of",
    "infer_market",
    "merge_rows",
    "read_cache",
    "save_cache",
    "scan_cache",
    "scan_file",
    "seam_jump",
    "write_json_atomic",
]
