# -*- coding: utf-8 -*-
"""行情落地层 / Landing fetched rows into ``market_quotes``.

抓下来的每一行日线，在这里变成一条 ``market_quotes``：
价格、质量状态、来源、标的、时间，样样可查。

六条规矩
--------
1. **这里是唯一写 ``market_quotes`` 的地方。**
   别的层要写行情，得从这里走 —— 这样"谁写进去的"永远查得到。
2. **没有价格的行不进库。**
   非正价既不是报价也不是缺失，是坏数据：它留在质量报告里，
   不进报价表（表里也存不下 —— ``price > 0`` 是硬约束）。
3. **坏行不删，标出来。**
   可疑前缀标 ``QUARANTINED``、跳变日标 ``SUSPECT``，
   历史全部留着，能追、能审、能解释"为什么这段没进回测"。
4. **落库是幂等的。**
   同一个来源、同一天、同一种价格重复落地不会变成两行
   （复合唯一键兜住），所以重跑一次抓取不会污染库。
5. **来源可以逐行不一样。**
   一批行情不一定是同一个来路 —— 代理接上的那段、模型合成的
   那些，跟真实行情必须分得开。``row_provenance`` 按日期逐行标，
   标错的直接报错，不静默写进去。
6. **库里那一串，就是算出来的那一串。**
   代理的校准与拼接都在**本位币空间**完成（尺度锚是人民币价之比），
   所以落库落的是引擎实际用的那一串，单位就是本位币 ——
   库里的数字与报告里的数字**逐行相等**，中间没有第二次换算，
   也就没有第二次口径。标的的原币记在 ``instruments.currency``，
   报价的单位记在 ``market_quotes.currency``，两件事不混。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Optional, Sequence

from ...core import quality
from ...core.errors import ValidationError
from ...core.provenance import PROVENANCE_ACTUAL, PROVENANCE_ALL
from ...domains.assets.models import FinancialInstrument
from ...domains.valuation.models import DataSource, MarketQuote
from ..database.connection import Database
from ..database.repositories.base import utc_now
from ..database.repositories.ledger import InstrumentRepository
from ..database.repositories.market import (
    DataSourceRepository,
    MarketQuoteRepository,
)

__all__ = [
    "LandingResult",
    "QuoteLanding",
    "infer_market",
]


def infer_market(symbol: str) -> str:
    """从符号猜市场。

    ``us*`` → 美股、``hk*`` → 港股、其余（``sh``/``sz``/``ix*``）→ A 股。
    """
    text = (symbol or "").lower()
    if text.startswith("us"):
        return "us"
    if text.startswith("hk"):
        return "hk"
    return "cn"


@dataclass(frozen=True)
class LandingResult:
    """一批行情落地的结果。"""

    instrument_id: str
    source_id: str
    symbol: str
    rows: int = 0
    quotes: int = 0
    skipped_no_price: int = 0
    provenance_counts: Optional[Dict[str, int]] = None
    report: Optional[quality.QualityReport] = None
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "instrument_id": self.instrument_id,
            "source_id": self.source_id,
            "symbol": self.symbol,
            "rows": self.rows,
            "quotes": self.quotes,
            "skipped_no_price": self.skipped_no_price,
            "provenance_counts": self.provenance_counts or {},
            "report": self.report.to_dict() if self.report else None,
            "detail": self.detail,
        }


class QuoteLanding:
    """把抓下来的日线落地成 ``market_quotes``。"""

    def __init__(self, database: Database):
        self.database = database
        conn = database.connection
        self.instruments = InstrumentRepository(conn)
        self.sources = DataSourceRepository(conn)
        self.quotes = MarketQuoteRepository(conn)

    # -- 标的与来源 ---------------------------------------------------
    def ensure_instrument(
        self,
        symbol: str,
        market: Optional[str] = None,
        currency: str = "CNY",
        quote_source: Optional[str] = None,
    ) -> str:
        """确保 ``instruments`` 里有这个标的，返回它的 id。

        id 是**确定性**的（``inst:<market>:<symbol>``）—— 同一个标的
        反复落地不会变成两条记录。
        """
        market = market or infer_market(symbol)
        found = self.instruments.get_by_symbol(market, symbol)
        if found is not None:
            return found.id
        instrument_id = "inst:%s:%s" % (market, symbol)
        self.instruments.save(
            FinancialInstrument(
                id=instrument_id,
                symbol=symbol,
                market=market,
                currency=currency,
                quote_source=quote_source,
            )
        )
        return instrument_id

    def ensure_source(
        self,
        source_id: str,
        name: Optional[str] = None,
        provider_type: str = "market_data",
        description: Optional[str] = None,
    ) -> str:
        """确保 ``data_sources`` 里有这个来源，返回它的 id。"""
        if self.sources.get(source_id) is None:
            self.sources.save(
                DataSource(
                    id=source_id,
                    name=name or source_id,
                    provider_type=provider_type,
                    description=description,
                )
            )
        return source_id

    # -- 落地 ---------------------------------------------------------
    def land(
        self,
        symbol: str,
        rows: Optional[Sequence[dict]],
        market: Optional[str] = None,
        currency: str = "CNY",
        source_id: Optional[str] = None,
        source_name: Optional[str] = None,
        provider_type: str = "market_data",
        provenance: str = PROVENANCE_ACTUAL,
        price_type: str = "close",
        instrument_id: Optional[str] = None,
        instrument_currency: Optional[str] = None,
        row_provenance: Optional[Dict[str, str]] = None,
        replace: bool = False,
    ) -> LandingResult:
        """把一批日线落地。

        返回的 :class:`LandingResult` 说清：落了多少条报价、
        有多少行因为没有价格进不去库、这批数据的成色。

        ``provenance``
            这一批的**默认**来源标记（``actual`` / ``proxy`` /
            ``synthetic`` / ``user_entered`` / ``imported``）。
        ``row_provenance``
            **逐行**的来源标记，键是日期。一条行情的来源可能不是
            一整批一个值 —— 代理接上的那段和真实行情来源不同，
            混成一批就再也分不开了。表里没有的日期用上面的默认值。
            写进去的值必须是真的来源标记，写错就报错，不静默放过 ——
            而且是**碰库之前**就报错：一次被拒的落地不许在库里留下半个标的。
        ``replace``
            ``True`` 表示**整段替换**：落地前先把这个标的在这个来源下、
            这种价格类型的旧行删掉，落地之后库里就是这一次的行情。
            行情是派生数据（缓存 + 引擎加工，随时能重算），留着上一代的
            残留行只会让"库里"和"报告里"对不上。账本才是不删东西的那张表。
        ``instrument_currency``
            标的的**原币**（``USD`` 之类）。默认跟 ``currency`` 一样。
            标的的原币与报价的单位是**两件事**：报价折成什么单位是口径问题，
            标的本来是什么币是事实问题 —— 混成一个字段，账本侧就会把
            一只美股 ETF 当成人民币资产看。
        """
        rows = list(rows or [])
        if provenance not in PROVENANCE_ALL:
            raise ValidationError(
                "未知的来源标记 %r（可用：%s）" % (provenance, ", ".join(PROVENANCE_ALL))
            )
        bad = sorted({v for v in (row_provenance or {}).values()
                      if v not in PROVENANCE_ALL})
        if bad:
            raise ValidationError(
                "未知的逐行来源标记 %s（可用：%s）"
                % (", ".join(repr(b) for b in bad), ", ".join(PROVENANCE_ALL))
            )
        source_id = source_id or ("src:%s" % symbol)
        tags, report = quality.assess_rows(rows)

        quotes = 0
        skipped_no_price = 0
        replaced = 0
        provenance_counts: Dict[str, int] = {}
        retrieved_at = utc_now()
        # 标的、来源、报价在**同一个事务**里落：失败整批回滚，
        # 不留"建了标的却没落报价"的半个摊子。
        with self.database.transaction():
            self.ensure_source(
                source_id,
                name=source_name or source_id,
                provider_type=provider_type,
            )
            if instrument_id is None:
                instrument_id = self.ensure_instrument(
                    symbol,
                    market=market,
                    currency=instrument_currency or currency,
                )
            if replace:
                replaced = self.quotes.delete_for(
                    instrument_id, source_id, price_type
                )
            for tag in tags:
                if tag.price is None or not tag.date:
                    skipped_no_price += 1
                    continue
                row_prov = (row_provenance or {}).get(tag.date, provenance)
                self.quotes.save(
                    MarketQuote(
                        id="q:%s:%s:%s:%s"
                        % (instrument_id, source_id, tag.date, price_type),
                        instrument_id=instrument_id,
                        source_id=source_id,
                        quote_date=date.fromisoformat(tag.date),
                        price=tag.price,
                        currency=currency,
                        price_type=price_type,
                        quality_status=tag.quality_status,
                        provenance=row_prov,
                        retrieved_at=retrieved_at,
                    )
                )
                provenance_counts[row_prov] = provenance_counts.get(row_prov, 0) + 1
                quotes += 1

        detail = "落地 %d 条报价" % quotes
        if replaced:
            detail += "（整段替换，删掉上一代的 %d 条）" % replaced
        if skipped_no_price:
            detail += "，%d 行没有价格进不去库（留在质量报告里）" % skipped_no_price
        if len(provenance_counts) > 1:
            detail += "，来源分布：%s" % "、".join(
                "%s %d 条" % (k, v) for k, v in sorted(provenance_counts.items())
            )
        detail += "；%s" % report.summary_zh()

        return LandingResult(
            instrument_id=instrument_id,
            source_id=source_id,
            symbol=symbol,
            rows=len(rows),
            quotes=quotes,
            skipped_no_price=skipped_no_price,
            provenance_counts=provenance_counts,
            report=report,
            detail=detail,
        )

    # -- 读回 ---------------------------------------------------------
    def quotes_for(
        self,
        symbol: str,
        market: Optional[str] = None,
        start: Optional[date] = None,
        end: Optional[date] = None,
    ) -> List[MarketQuote]:
        """读回某个标的的报价（按日期升序）。

        **读路径不写库**：标的没落地过就返回空列表，
        而不是顺手给它建一行 —— 读函数有副作用是很坏的品味。
        """
        market = market or infer_market(symbol)
        found = self.instruments.get_by_symbol(market, symbol)
        if found is None:
            return []
        return self.quotes.list_for_instrument(found.id, start=start, end=end)
