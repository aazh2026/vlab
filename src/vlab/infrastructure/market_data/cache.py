# -*- coding: utf-8 -*-
"""行情缓存的落地与覆盖闸 / Writing the JSON cache without losing history.

这一层只管**文件**。它做三件事：

1. **原子写**：先写临时文件、fsync、再 ``os.replace``。
   写到一半被杀，磁盘上留下的还是完整的旧文件，而不是半截 JSON。
2. **覆盖闸**：缓存**永远不许变短**。
3. **接缝守卫**：合并之前先看接缝处的价格跳不跳。

为什么是"按日期合并"而不是"新数据覆盖旧数据"
------------------------------------------------
前复权序列每次分红都会**整体重算**。

* 新数据直接覆盖旧数据 → 一个刚出故障的源返回 4000 行，就能把
  6514 行的历史截短（第二轮外部审查抓到的正是这个洞）。
* 无条件合并两个复权版本 → 同一个日期上混进两套复权口径，
  接缝处会造出一个**假的**跳变。

所以规矩是：**同一天旧值保留**，新数据只补旧缓存没有的日子。
这样缓存只增不减 —— **短历史覆盖不了长历史** —— 而且缓存内部始终
是同一个复权版本，接缝处不会出现口径断裂。

另一条规矩：**脏数据不删**。缓存里保存抓下来的原始行，
"前复权伪影"由读入口裁掉（``engine.load_series``），落地层再逐行打
``quality_status`` 存进 ``market_quotes``。数据还在，只是不参与计算 ——
这件事**说得出来、查得到**。
"""
from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...core.quality import IMPOSSIBLE_MOVE

__all__ = [
    "CacheOutcome",
    "Coverage",
    "coverage_of",
    "merge_rows",
    "read_cache",
    "save_cache",
    "seam_jump",
    "write_json_atomic",
]


@dataclass(frozen=True)
class Coverage:
    """一段序列覆盖了哪些日子。"""

    n: int
    first: Optional[str] = None
    last: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {"n": self.n, "first": self.first, "last": self.last}

    def __str__(self) -> str:  # pragma: no cover - 只是给人看
        return _fmt_coverage(self)


@dataclass(frozen=True)
class CacheOutcome:
    """一次缓存落地的结果 —— 写没写、为什么、覆盖了哪些日子。"""

    written: bool
    refused: bool
    reason: str
    detail: str
    added: int = 0
    rows: List[dict] = field(default_factory=list)
    coverage_before: Optional[Coverage] = None
    coverage_after: Optional[Coverage] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "written": self.written,
            "refused": self.refused,
            "reason": self.reason,
            "detail": self.detail,
            "added": self.added,
            "coverage_before": (
                self.coverage_before.to_dict() if self.coverage_before else None
            ),
            "coverage_after": (
                self.coverage_after.to_dict() if self.coverage_after else None
            ),
        }


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def _row_date(row) -> Optional[str]:
    if not isinstance(row, dict):
        return None
    day = row.get("d")
    return day if isinstance(day, str) and day else None


def _row_price(row) -> Optional[float]:
    """这一行的收盘价（只认正数）。"""
    if not isinstance(row, dict):
        return None
    value = row.get("c")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        price = float(value)
    except (TypeError, ValueError):  # pragma: no cover - float 转换极少失败
        return None
    if not math.isfinite(price) or price <= 0:
        return None
    return price


def _fmt_coverage(cov: Optional[Coverage]) -> str:
    if cov is None:
        return "空"
    if cov.first and cov.last and cov.first != cov.last:
        return "%d 行（%s → %s）" % (cov.n, cov.first, cov.last)
    return "%d 行" % cov.n


def coverage_of(rows: Optional[Sequence[dict]]) -> Optional[Coverage]:
    """一段序列覆盖了哪些日子（按**不同**的日子数算）。"""
    days = sorted(d for d in (_row_date(r) for r in rows or []) if d)
    if not days:
        return None
    return Coverage(n=len(days), first=days[0], last=days[-1])


# --------------------------------------------------------------------------
# 读写
# --------------------------------------------------------------------------
def read_cache(path: str) -> List[dict]:
    """读缓存。

    坏文件当**空缓存**处理（不抛异常）—— 抓取失败时上层靠"缓存还在"
    来兜底，但一个读不出来的缓存本来就等于没有缓存。
    """
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [r for r in data if isinstance(r, dict)]


def write_json_atomic(path: str, payload: Any) -> None:
    """原子写 JSON：临时文件 → fsync → ``os.replace``。

    写到一半被杀（或者磁盘满了），磁盘上留下的还是**完整的旧文件**，
    不会变成半截 JSON —— 半截 JSON 会让下一次读取直接当空缓存，
    相当于静默丢掉一段历史。
    """
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".vlab-cache-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:  # pragma: no cover - 临时文件可能已经不在了
            pass
        raise


# --------------------------------------------------------------------------
# 覆盖闸
# --------------------------------------------------------------------------
def merge_rows(
    old_rows: Optional[Sequence[dict]], new_rows: Optional[Sequence[dict]]
) -> Tuple[List[dict], int]:
    """按日期合并：**同一天旧值保留**，新数据只补没有的日子。

    返回 ``(合并结果, 新增天数)``。

    为什么旧值优先：前复权序列每次分红都会整体重算，新旧两套复权口径
    混在一起会在接缝处造出假跳变。旧值优先 = 缓存内部始终同一口径。
    """
    by_day: Dict[str, dict] = {}
    for row in old_rows or []:
        day = _row_date(row)
        if day:
            by_day[day] = row
    added = 0
    for row in new_rows or []:
        day = _row_date(row)
        if not day or day in by_day:
            continue
        by_day[day] = row
        added += 1
    return [by_day[k] for k in sorted(by_day)], added


def seam_jump(
    old_rows: Optional[Sequence[dict]], new_rows: Optional[Sequence[dict]]
) -> Optional[float]:
    """接缝处的价格跳变（``|log(新 / 旧)|``）。

    接缝 = 旧缓存最后一天 → 新数据里第一天更晚的那天。
    没有接缝（新数据没有比旧缓存更新的部分）返回 ``None``。
    """
    old_by_day: Dict[str, dict] = {}
    for row in old_rows or []:
        day = _row_date(row)
        if day:
            old_by_day[day] = row
    new_by_day: Dict[str, dict] = {}
    for row in new_rows or []:
        day = _row_date(row)
        if day:
            new_by_day[day] = row
    if not old_by_day or not new_by_day:
        return None
    last_old = max(old_by_day)
    later = [d for d in new_by_day if d > last_old]
    if not later:
        return None
    old_price = _row_price(old_by_day[last_old])
    new_price = _row_price(new_by_day[min(later)])
    if old_price is None or new_price is None:
        return None
    return abs(math.log(new_price / old_price))


def save_cache(path: str, new_rows: Optional[Sequence[dict]]) -> CacheOutcome:
    """把新抓到的行情并进缓存。**缓存永远不许变短。**

    返回 :class:`CacheOutcome`，说清：写没写、为什么、加了几天、
    覆盖范围变化。报告与 CLI 直接用它的 ``detail``。
    """
    old_rows = read_cache(path)
    before = coverage_of(old_rows)
    incoming = list(new_rows or [])

    if not incoming:
        return CacheOutcome(
            written=False,
            refused=False,
            reason="no_rows",
            detail="没有新数据，缓存保持原样（%s）。" % _fmt_coverage(before),
            added=0,
            rows=old_rows,
            coverage_before=before,
            coverage_after=before,
        )

    if not old_rows:
        write_json_atomic(path, incoming)
        after = coverage_of(incoming)
        return CacheOutcome(
            written=True,
            refused=False,
            reason="no_cache",
            detail="缓存原本是空的，写入 %s。" % _fmt_coverage(after),
            added=after.n if after else 0,
            rows=incoming,
            coverage_before=before,
            coverage_after=after,
        )

    jump = seam_jump(old_rows, incoming)
    if jump is not None and jump > IMPOSSIBLE_MOVE:
        return CacheOutcome(
            written=False,
            refused=True,
            reason="refused_seam",
            detail=(
                "接缝处价格跳变 %.1f%%（超过 %.0f%% 的门槛）—— 新旧两批数据"
                "不是一个口径，拒绝合并，缓存保持 %s。"
                % (jump * 100.0, IMPOSSIBLE_MOVE * 100.0, _fmt_coverage(before))
            ),
            added=0,
            rows=old_rows,
            coverage_before=before,
            coverage_after=before,
        )

    merged, added = merge_rows(old_rows, incoming)
    after = coverage_of(merged)

    # 覆盖闸的最后一道：合并之后**必须**不比原来短。
    if before is not None and after is not None and after.n < before.n:  # pragma: no cover
        return CacheOutcome(
            written=False,
            refused=True,
            reason="refused_shorter",
            detail="合并后会变短，拒绝写入。",
            added=0,
            rows=old_rows,
            coverage_before=before,
            coverage_after=before,
        )

    if added == 0:
        detail = "新数据 %d 行，缓存 %s；没有新增日子，缓存保持不变。" % (
            len(incoming),
            _fmt_coverage(before),
        )
        if before is not None and len(incoming) < before.n:
            detail += "（新数据比缓存短，不会覆盖它。）"
        return CacheOutcome(
            written=False,
            refused=False,
            reason="unchanged",
            detail=detail,
            added=0,
            rows=merged,
            coverage_before=before,
            coverage_after=after,
        )

    write_json_atomic(path, merged)
    detail = "并入 %d 天，缓存 %s → %s。" % (
        added,
        _fmt_coverage(before),
        _fmt_coverage(after),
    )
    if before is not None and len(incoming) < before.n:
        detail += "（新数据比缓存短，只补了缺的日子，旧历史原样保留。）"
    return CacheOutcome(
        written=True,
        refused=False,
        reason="merged",
        detail=detail,
        added=added,
        rows=merged,
        coverage_before=before,
        coverage_after=after,
    )
