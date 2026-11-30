"""实验语义：这份回测允许用哪些数据。

第二轮外部审查第 1 条指出的问题不是"窗口不够长"，而是"用了当时拿不到的
数据"。所以这里把两件事分开：

* **时间窗口**（``vlab.windows``）：从哪天算到哪天。
* **数据可用性语义**（本模块）：哪些行允许进入序列。

三种语义
--------

``investable``（可投）
    只用真实上市、当时真能买到的行情。上市前空仓。
``reconstructed``（重建）
    允许用**事后校准**的指数代理把上市前的历史补上，用来重建更长的历史。
    这是本项目长口径窗口（2008–）现在的做法，也是默认口径。
``point_in_time``（时点）
    只用历史时点已经能拿到的信息与资产。

差别不在措辞，在**哪些行能进序列**：

* 代理行的校准（尺度锚 ``scale = etf_px[trusted] / px_map[ref]``）和准入
  （"这个代理合不合格"的判断）用的都是上市**之后**的数据，所以
  ``investable`` 与 ``point_in_time`` 都不收代理行。
* 对账不过的那段历史是**坏数据**（前复权伪影，年度收益差最大 +248pp），
  任何语义都不能用 —— 数据不真的东西，多准的代理也救不回来。
* 合成行（货币 ETF 复利、股息近似）是**事先写死的规则**，参数是常量，
  不依赖任何"后来才知道"的事实，三种语义都收 —— 但必须单独计数披露。

在今天的缓存上，``investable`` 与 ``point_in_time`` 落到同一批行：
管道里唯一的未来信息来源就是指数代理。两者的区别在**声明的强度** ——
``investable`` 说的是"你当时买得到"，``point_in_time`` 说的是"你当时算得
出来"。等哪天真有带 ``retrieved_at`` 的历史快照进来，两者才会分开。

残留的后见也要说清楚
--------------------

即使在 ``point_in_time`` 下，**裁掉坏数据段的边界**仍然是事后才定下来的：
我们今天知道 2009–2014 那段与指数对不上账，可是在 2009 年当天并不知道。
所以 ``point_in_time`` 去掉的是**最大的一块**后见（代理的校准与准入），
不是全部。它给出的差值因此是后见影响的**下界**，不是上界。
"""

from dataclasses import dataclass
from typing import Dict

__all__ = [
    "Semantics",
    "SEMANTICS",
    "SEMANTIC_INVESTABLE",
    "SEMANTIC_RECONSTRUCTED",
    "SEMANTIC_POINT_IN_TIME",
    "DEFAULT_SEMANTICS",
    "semantics_of",
]

SEMANTIC_INVESTABLE = "investable"
SEMANTIC_RECONSTRUCTED = "reconstructed"
SEMANTIC_POINT_IN_TIME = "point_in_time"


@dataclass(frozen=True)
class Semantics:
    """一种实验语义。

    ``allow_proxy``
        允许不允许"事后校准的指数代理"接进历史。
    ``trim_untrusted``
        要不要裁掉与跟踪指数对不上账的那段坏数据。
    """

    key: str
    label_zh: str
    label_en: str
    allow_proxy: bool
    trim_untrusted: bool
    note_zh: str
    note_en: str


SEMANTICS: Dict[str, Semantics] = {
    SEMANTIC_INVESTABLE: Semantics(
        key=SEMANTIC_INVESTABLE,
        label_zh="可投口径",
        label_en="Investable",
        allow_proxy=False,
        trim_untrusted=True,
        note_zh=(
            "只用真实上市、当时真能买到的行情；上市前是现金，"
            "不拿任何事后校准出来的东西补历史。"
        ),
        note_en=(
            "Only prices that were really listed and buyable at the time; "
            "before listing the position is cash, and nothing calibrated "
            "after the fact is used to fill the gap."
        ),
    ),
    SEMANTIC_RECONSTRUCTED: Semantics(
        key=SEMANTIC_RECONSTRUCTED,
        label_zh="事后重建口径",
        label_en="Reconstructed",
        allow_proxy=True,
        trim_untrusted=True,
        note_zh=(
            "允许用事后校准的指数代理把上市前的历史补齐，"
            "用来重建更长的历史。**这是重建，不是时点回测。**"
        ),
        note_en=(
            "Allows an index proxy calibrated after the fact to fill the "
            "history before listing. This is a reconstruction, not a "
            "point-in-time backtest."
        ),
    ),
    SEMANTIC_POINT_IN_TIME: Semantics(
        key=SEMANTIC_POINT_IN_TIME,
        label_zh="时点口径",
        label_en="Point-in-time",
        allow_proxy=False,
        trim_untrusted=True,
        note_zh=(
            "只用历史时点已经能拿到的信息与资产：代理的校准与准入都用了"
            "上市之后的数据，所以它进不来。裁掉坏数据段的边界仍然是"
            "事后定的，所以这里给出的差值是后见影响的**下界**。"
        ),
        note_en=(
            "Only information and assets that were already available at the "
            "time: the proxy was calibrated and admitted with data from "
            "after listing, so it cannot be used. The boundary where broken "
            "data is trimmed is still drawn with hindsight, so the gap "
            "reported here is a lower bound on the hindsight effect."
        ),
    ),
}

DEFAULT_SEMANTICS = SEMANTIC_RECONSTRUCTED


def semantics_of(key: str) -> Semantics:
    """按名字取一种语义；不认识的名字直接报错（不许静默退回默认）。"""
    if key not in SEMANTICS:
        raise ValueError(
            "unknown experiment semantics: %r (known: %s)"
            % (key, ", ".join(sorted(SEMANTICS)))
        )
    return SEMANTICS[key]
