# -*- coding: utf-8 -*-
"""数据体检 / Look the cached quotes over before the engine does.

为什么要一条"体检"命令
----------------------
回测的入口校验（:mod:`vlab.core.validation`）能挡住坏数据**流进回测**，
但它答不了另一个问题：

    **我这份缓存里到底有没有脏点？脏在哪一天？引擎会怎么处理它？**

所以这里把每个缓存文件摊开来看：

* 哪些行是脏的（非正价、NaN、单日跳变）；
* 引擎读入口会**裁掉多少天**（:func:`vlab.core.quality.untrusted_cut`）；
* 哪些问题**裁不掉**（日期重复 / 逆序、日期格式不对、行结构不对）——
  这类问题会让回测在门口就抛异常，必须先修缓存。

体检与入口校验用的是**同一套判定**（:func:`vlab.core.validation.check_rows`），
所以不会出现"体检说没问题，一跑起来炸了"这种事。

两类问题的区别要保留
--------------------
* **可裁掉**：引擎读入口本来就会把那一段裁掉 —— 这不是错误，但要**说出来**
  （这一刀砍掉了多少天）；
* **裁不掉**：只能报错 —— 这才是体检真正要拦的东西。
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Sequence

from ...core.quality import untrusted_cut
from ...core.validation import Issue, check_rows

__all__ = ["scan_cache", "scan_file"]


def _asset_of(filename: str) -> str:
    """``sh510300.json`` → ``sh510300``。"""
    return filename[:-5] if filename.endswith(".json") else filename


def scan_file(path: str, asset: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """体检一个缓存文件。

    返回 ``None`` 表示"这个文件不是行情行列表"（比如汇率的元数据文件），
    直接跳过 —— 不是所有 JSON 都是行情。
    """
    name = asset or _asset_of(os.path.basename(path))
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception as exc:
        return {
            "file": os.path.basename(path),
            "asset": name,
            "n_rows": 0,
            "n_usable": 0,
            "n_dropped": 0,
            "dropped_from": None,
            "issues": [],
            "n_blocking": 1,
            "status": "fail",
            "error": "读不出来：{0}".format(exc),
        }
    if not isinstance(payload, list) or not all(
        isinstance(row, dict) for row in payload
    ):
        return None
    rows = [row for row in payload if isinstance(row, dict)]
    issues = check_rows(rows, name)
    cut = untrusted_cut(rows)
    blocking = [issue for issue in issues if issue.blocking]
    status = "fail" if blocking else ("warn" if issues else "pass")
    return {
        "file": os.path.basename(path),
        "asset": name,
        "n_rows": len(rows),
        "n_usable": len(rows) - cut,
        "n_dropped": cut,
        "dropped_from": rows[cut]["d"] if cut < len(rows) else None,
        "issues": [issue.to_dict() for issue in issues],
        "n_blocking": len(blocking),
        "status": status,
    }


def scan_cache(
    data_dir: str, files: Optional[Sequence[str]] = None
) -> Dict[str, Any]:
    """体检整个缓存目录。

    ``files`` 给定时只体检这几个文件名（测试与定点检查用）。
    """
    names = list(files) if files else sorted(
        name for name in os.listdir(data_dir) if name.endswith(".json")
    )
    reports: List[Dict[str, Any]] = []
    skipped: List[str] = []
    for name in names:
        path = os.path.join(data_dir, name)
        if not os.path.exists(path):
            skipped.append(name)
            continue
        report = scan_file(path, asset=_asset_of(name))
        if report is None:
            skipped.append(name)
            continue
        reports.append(report)

    n_blocking = sum(report["n_blocking"] for report in reports)
    n_issues = sum(len(report["issues"]) for report in reports)
    n_with_issues = sum(1 for report in reports if report["issues"])
    status = "fail" if n_blocking else ("warn" if n_issues else "pass")
    return {
        "data_dir": os.path.abspath(data_dir),
        "files": reports,
        "skipped": skipped,
        "n_files": len(reports),
        "n_files_with_issues": n_with_issues,
        "n_issues": n_issues,
        "n_blocking": n_blocking,
        "status": status,
    }
