# -*- coding: utf-8 -*-
"""导入中心 / Import center —— CSV 进账本的**唯一入口**。

流程
----
``Upload → Detect → Map → Preview → Validate → Commit → Reconcile``

七步都在这里，每一步都留下可以复查的痕迹（批次 + 逐行 + 审计）。

三条纪律
--------
1. **导入绝不直接写正式业务表。** 先落到 ``import_rows``（staging），
   校验通过、用户确认之后才进正式数据（PRD F08）。
2. **重复导入同一份 CSV 不产生重复交易**（R9）。去重靠**确定性 id**：
   同一行数据永远算出同一个 id，再导一次就是"已经存在"，不是"又记一笔"。
3. **坏行不拖累好行**（部分成功）。每一行一个 SAVEPOINT：
   这一行失败只回滚这一行，其余照常入库，最后在批次里说清楚"成功几行、失败几行、错在哪行"。

关于"只从今天开始记"
------------------
用户已经拍板：V1.0 **不重建导入日之前的历史**。所以导入持仓 CSV 时，
建立的是**今天**的基线仓位（记成一笔当日 ``BUY``），不是"回填一笔三年前的买入"。
导入交易流水 CSV 时则尊重流水里的日期 —— 那是真实发生过的交易，不是重建。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.errors import MissingDataError, ValidationError
from ..core.dates import parse_date
from ..domains.accounts.models import Account
from ..domains.assets.models import Asset
from ..domains.transactions.models import (
    TX_ADJUSTMENT,
    TX_BUY,
    TX_DEPOSIT,
    TX_DIVIDEND,
    TX_FEE,
    TX_INTEREST,
    TX_SELL,
    TX_SPLIT,
    TX_TRANSFER,
    TX_WITHDRAW,
    TRANSACTION_TYPES,
    Transaction,
)
from ..domains.valuation.models import Valuation
from ..domains.wealth.rules import HoldingGap
from ..infrastructure.database.connection import Database
from ..infrastructure.database.repositories import (
    ImportBatchRepository,
    ImportRowRepository,
)
from .ledger import LedgerService, new_id

__all__ = [
    "ImportService",
    "ImportTemplate",
    "TEMPLATES",
    "detect_columns",
]


@dataclass(frozen=True)
class ImportTemplate:
    """一种导入模板：字段说明 + 列名别名。"""

    name: str
    label: str
    fields: Tuple[str, ...]
    required: Tuple[str, ...] = ()
    aliases: Dict[str, Tuple[str, ...]] = field(default_factory=dict)

    def column_for(self, field_name: str, headers: Sequence[str]) -> Optional[str]:
        """在表头里找一个能代表这个字段的列名。"""
        wanted = [field_name] + list(self.aliases.get(field_name, ()))
        lowered = {h.strip().lower(): h for h in headers}
        for candidate in wanted:
            hit = lowered.get(candidate.strip().lower())
            if hit is not None:
                return hit
        return None


#: 交易类型的中英文别名 → 内部类型。
_TX_TYPE_ALIASES = {
    "buy": TX_BUY, "b": TX_BUY, "买入": TX_BUY, "买": TX_BUY, "证券买入": TX_BUY,
    "sell": TX_SELL, "s": TX_SELL, "卖出": TX_SELL, "卖": TX_SELL, "证券卖出": TX_SELL,
    "deposit": TX_DEPOSIT, "存入": TX_DEPOSIT, "入金": TX_DEPOSIT, "存款": TX_DEPOSIT,
    "withdraw": TX_WITHDRAW, "取出": TX_WITHDRAW, "出金": TX_WITHDRAW, "取现": TX_WITHDRAW,
    "dividend": TX_DIVIDEND, "分红": TX_DIVIDEND, "利息股息": TX_DIVIDEND,
    "interest": TX_INTEREST, "利息": TX_INTEREST,
    "fee": TX_FEE, "手续费": TX_FEE, "费用": TX_FEE, "佣金": TX_FEE,
    "split": TX_SPLIT, "拆股": TX_SPLIT, "拆分": TX_SPLIT,
    "transfer": TX_TRANSFER, "转账": TX_TRANSFER, "转存": TX_TRANSFER,
    "adjustment": TX_ADJUSTMENT, "调整": TX_ADJUSTMENT, "冲正": TX_ADJUSTMENT,
}

#: 资产类型别名 → 内部类型。
_ASSET_TYPE_ALIASES = {
    "cash": "cash", "现金": "cash", "存款": "cash",
    "stock": "stock", "股票": "stock", "equity": "stock",
    "fund": "fund", "基金": "fund", "etf": "fund",
    "bond": "bond", "债券": "bond",
    "metal": "metal", "贵金属": "metal", "gold": "metal",
    "property": "property", "房产": "property", "real_estate": "property", "房地产": "property",
    "other": "other", "其他": "other",
}

_COMMON_ALIASES = {
    "currency": ("currency", "ccy", "币种", "货币", "单位"),
    "notes": ("notes", "note", "memo", "remark", "comment", "备注", "说明"),
    "account": ("account", "account_name", "account_id", "账户", "账户名", "开户行"),
}

TEMPLATES: Dict[str, ImportTemplate] = {
    "transaction": ImportTemplate(
        name="transaction",
        label="交易流水",
        fields=(
            "date", "type", "symbol", "name", "quantity", "price",
            "amount", "fee", "currency", "account", "reference", "notes",
        ),
        required=("date",),
        aliases={
            "date": ("date", "trade_date", "transaction_date", "日期", "交易日期", "成交日期", "time"),
            "type": ("type", "side", "action", "operation", "类型", "交易类型", "方向"),
            "symbol": ("symbol", "code", "ticker", "代码", "证券代码", "股票代码"),
            "name": ("name", "asset_name", "名称", "证券名称", "资产名称"),
            "quantity": ("quantity", "qty", "shares", "volume", "数量", "股数", "份额"),
            "price": ("price", "unit_price", "单价", "成交价", "价格"),
            "amount": ("amount", "value", "total", "turnover", "金额", "成交金额", "发生额"),
            "fee": ("fee", "commission", "手续费", "费用", "佣金", "税费"),
            "reference": ("reference", "external_reference", "id", "order_id", "流水号", "交易编号", "凭证号"),
            **_COMMON_ALIASES,
        },
    ),
    "asset": ImportTemplate(
        name="asset",
        label="资产",
        fields=(
            "name", "type", "symbol", "currency", "category", "account",
            "quantity", "cost", "notes",
        ),
        required=("name",),
        aliases={
            "name": ("name", "asset_name", "名称", "资产名称"),
            "type": ("type", "asset_type", "类别", "类型", "资产类型"),
            "symbol": ("symbol", "code", "ticker", "代码", "证券代码"),
            "category": ("category", "asset_class", "分类", "大类"),
            "quantity": ("quantity", "qty", "shares", "数量", "份额", "持仓"),
            "cost": ("cost", "cost_basis", "avg_cost", "unit_cost", "成本", "成本价", "持仓成本"),
            **_COMMON_ALIASES,
        },
    ),
    "valuation": ImportTemplate(
        name="valuation",
        label="估值",
        fields=("name", "symbol", "date", "amount", "currency", "method", "source", "notes"),
        required=("amount",),
        aliases={
            "name": ("name", "asset_name", "名称", "资产名称"),
            "symbol": ("symbol", "code", "ticker", "代码", "证券代码"),
            "date": ("date", "valuation_date", "as_of", "日期", "估值日期", "估值日"),
            "amount": ("amount", "value", "market_value", "金额", "估值", "市值"),
            "method": ("method", "valuation_method", "估值方式", "方式"),
            "source": ("source", "data_source", "来源"),
            **_COMMON_ALIASES,
        },
    ),
}


def detect_columns(headers: Sequence[str], import_type: str) -> Dict[str, str]:
    """猜一猜 CSV 的哪一列对应哪个字段。

    猜错了不要紧 —— 用户可以在 :meth:`ImportService.set_mapping` 里改。
    猜的结果只是**建议**，不是决定。
    """
    template = TEMPLATES.get(import_type)
    if template is None:
        raise ValidationError("未知的导入类型：%r（可选 %s）" % (import_type, ", ".join(TEMPLATES)))
    mapping: Dict[str, str] = {}
    for field_name in template.fields:
        column = template.column_for(field_name, headers)
        if column is not None:
            mapping[field_name] = column
    return mapping


def _stable_id(prefix: str, *parts: Any) -> str:
    """确定性 id：同样的输入永远算出同样的 id。

    这是"重复导入不产生重复交易"（R9）的地基 —— 不能用随机 id，
    否则第二次导入就会多一笔。
    """
    raw = "|".join("" if p is None else str(p) for p in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return "%s_%s" % (prefix, digest)


def _to_decimal(value: Any, field_name: str) -> Optional[Decimal]:
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("¥", "").replace("$", "")
    if text == "" or text in {"-", "--", "—"}:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValidationError("%s 不是数字：%r" % (field_name, value))


def _pick(row: Dict[str, Any], mapping: Dict[str, str], field_name: str) -> Optional[str]:
    column = mapping.get(field_name)
    if column is None or column not in row:
        return None
    value = row.get(column)
    if value is None:
        return None
    text = str(value).strip()
    return text if text != "" else None


class ImportService:
    """CSV 导入中心。

    用法::

        svc = ImportService(db)
        batch = svc.stage("券商流水.csv", "transaction", rows)
        svc.validate(batch["id"])
        print(svc.preview(batch["id"]))
        svc.commit(batch["id"], dry_run=True)
        svc.commit(batch["id"])
    """

    def __init__(self, database: Database, ledger: Optional[LedgerService] = None):
        self.db = database
        self.ledger = ledger if ledger is not None else LedgerService(database)
        conn = database.connection
        self.batches = ImportBatchRepository(conn)
        self.rows = ImportRowRepository(conn)

    # -- 第一步：Upload / staging --------------------------------------
    def stage(
        self,
        file_name: str,
        import_type: str,
        rows: Sequence[Dict[str, Any]],
        batch_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """把 CSV 的行**暂存**起来。

        这一步**不碰**正式业务表 —— 只写 ``import_batches`` 与 ``import_rows``。
        """
        if import_type not in TEMPLATES:
            raise ValidationError(
                "未知的导入类型：%r（可选 %s）" % (import_type, ", ".join(TEMPLATES))
            )
        bid = batch_id or new_id("imp")
        headers: List[str] = []
        for row in rows:
            for key in row.keys():
                if key not in headers:
                    headers.append(key)
        mapping = detect_columns(headers, import_type)
        with self.db.transaction():
            self.batches.save(
                bid,
                file_name=file_name,
                import_type=import_type,
                status="staged",
                total_rows=len(rows),
            )
            for index, row in enumerate(rows, start=1):
                self.rows.save(
                    row_id="%s_r%d" % (bid, index),
                    batch_id=bid,
                    row_number=index,
                    raw_data=json.dumps(row, ensure_ascii=False, sort_keys=True),
                    status="pending",
                )
            self.ledger._audit(
                "import_batch",
                bid,
                "stage",
                after={
                    "file_name": file_name,
                    "import_type": import_type,
                    "total_rows": len(rows),
                    "mapping": mapping,
                },
            )
        return {
            "batch_id": bid,
            "import_type": import_type,
            "total_rows": len(rows),
            "detected_mapping": mapping,
            "headers": headers,
        }

    def set_mapping(self, batch_id: str, mapping: Dict[str, str]) -> Dict[str, str]:
        """改列名映射（Detect 猜错了的时候用）。"""
        batch = self.batches.get(batch_id)
        if batch is None:
            raise MissingDataError("导入批次不存在：%s" % batch_id)
        rows = self.rows.list_for_batch(batch_id)
        for row in rows:
            raw = json.loads(row["raw_data"])
            self.rows.save(
                row_id=row["id"],
                batch_id=batch_id,
                row_number=int(row["row_number"]),
                raw_data=row["raw_data"],
                status="pending",
                normalized_data=None,
                error_message=None,
            )
        self.ledger._audit(
            "import_batch", batch_id, "map", after={"mapping": mapping}
        )
        return mapping

    # -- 第二步：Validate ----------------------------------------------
    def validate(
        self,
        batch_id: str,
        household_id: str,
        mapping: Optional[Dict[str, str]] = None,
        import_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        """逐行校验，把结果写回 staging 表。

        好的行标 ``valid``，坏的行标 ``invalid`` 并写清楚**错在哪一行、为什么**。
        """
        batch = self.batches.get(batch_id)
        if batch is None:
            raise MissingDataError("导入批次不存在：%s" % batch_id)
        import_type = str(batch["import_type"])
        template = TEMPLATES[import_type]
        rows = self.rows.list_for_batch(batch_id)
        if mapping is None:
            headers = list(json.loads(rows[0]["raw_data"]).keys()) if rows else []
            mapping = detect_columns(headers, import_type)
        household = self.ledger.households.get(household_id)
        if household is None:
            raise MissingDataError("家庭不存在：%s" % household_id)
        when = import_date or date.today()
        counts = {"valid": 0, "invalid": 0, "duplicate": 0, "pending": 0}
        problems: List[Dict[str, Any]] = []
        with self.db.transaction():
            for row in rows:
                raw = json.loads(row["raw_data"])
                try:
                    payload = self._normalize(
                        import_type, template, raw, mapping, household, when
                    )
                    duplicate = self._is_duplicate(import_type, household_id, payload)
                    status = "duplicate" if duplicate else "valid"
                    counts[status] += 1
                    self.rows.save(
                        row_id=row["id"],
                        batch_id=batch_id,
                        row_number=int(row["row_number"]),
                        raw_data=row["raw_data"],
                        status=status,
                        normalized_data=json.dumps(
                            payload, ensure_ascii=False, sort_keys=True, default=str
                        ),
                        error_message="与已有记录重复" if duplicate else None,
                    )
                    if duplicate:
                        problems.append(
                            {
                                "row_number": int(row["row_number"]),
                                "message": "与已有记录重复（导入不会重复记账）",
                            }
                        )
                except ValidationError as exc:
                    counts["invalid"] += 1
                    problems.append(
                        {"row_number": int(row["row_number"]), "message": str(exc)}
                    )
                    self.rows.save(
                        row_id=row["id"],
                        batch_id=batch_id,
                        row_number=int(row["row_number"]),
                        raw_data=row["raw_data"],
                        status="invalid",
                        error_message=str(exc),
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    counts["invalid"] += 1
                    message = "这一行读不懂：%s" % exc
                    problems.append({"row_number": int(row["row_number"]), "message": message})
                    self.rows.save(
                        row_id=row["id"],
                        batch_id=batch_id,
                        row_number=int(row["row_number"]),
                        raw_data=row["raw_data"],
                        status="invalid",
                        error_message=message,
                    )
            self.batches.save(
                batch_id,
                file_name=str(batch["file_name"]),
                import_type=import_type,
                status="validated",
                total_rows=int(batch["total_rows"]),
                success_rows=counts["valid"],
                error_rows=counts["invalid"],
                skipped_rows=counts["duplicate"],
            )
            self.ledger._audit(
                "import_batch",
                batch_id,
                "validate",
                after=dict(counts),
            )
        return {
            "batch_id": batch_id,
            "counts": counts,
            "problems": problems,
            "mapping": mapping,
        }

    # -- 第三步：Preview -----------------------------------------------
    def preview(self, batch_id: str, limit: int = 20) -> Dict[str, Any]:
        """预览：能进的会变成什么，进不了的错在哪。"""
        batch = self.batches.get(batch_id)
        if batch is None:
            raise MissingDataError("导入批次不存在：%s" % batch_id)
        rows = self.rows.list_for_batch(batch_id)
        counts = self.rows.count_by_status(batch_id)
        problems = [
            {
                "row_number": int(r["row_number"]),
                "status": r["status"],
                "message": r["error_message"] or "",
            }
            for r in rows
            if r["status"] in ("invalid", "duplicate")
        ]
        sample = [
            {
                "row_number": int(r["row_number"]),
                "status": r["status"],
                "data": json.loads(r["raw_data"]) if r["raw_data"] else {},
            }
            for r in rows[:limit]
        ]
        return {
            "batch_id": batch_id,
            "file_name": batch["file_name"],
            "import_type": batch["import_type"],
            "status": batch["status"],
            "counts": counts,
            "total_rows": int(batch["total_rows"]),
            "problems": problems[:limit],
            "problem_count": len(problems),
            "sample": sample,
        }

    # -- 第四步：Commit -------------------------------------------------
    def commit(
        self,
        batch_id: str,
        household_id: str,
        mapping: Optional[Dict[str, str]] = None,
        dry_run: bool = False,
        import_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        """把校验通过的行写进正式数据。

        * ``dry_run=True``：**只报告会发生什么**，一个字都不写。
        * 部分成功：每一行一个 SAVEPOINT，坏行只回滚自己。
        * 重复的行标 ``duplicate``/``skipped``，**不重复记账**。
        """
        batch = self.batches.get(batch_id)
        if batch is None:
            raise MissingDataError("导入批次不存在：%s" % batch_id)
        import_type = str(batch["import_type"])
        template = TEMPLATES[import_type]
        rows = self.rows.list_for_batch(batch_id)
        if mapping is None:
            headers = list(json.loads(rows[0]["raw_data"]).keys()) if rows else []
            mapping = detect_columns(headers, import_type)
        household = self.ledger.households.get(household_id)
        if household is None:
            raise MissingDataError("家庭不存在：%s" % household_id)
        when = import_date or date.today()
        imported = 0
        skipped = 0
        failed = 0
        details: List[Dict[str, Any]] = []
        for row in rows:
            row_number = int(row["row_number"])
            status = str(row["status"])
            if status == "duplicate":
                skipped += 1
                details.append({"row_number": row_number, "result": "skipped_duplicate"})
                continue
            if status == "imported":
                # 这个批次已经提交过了 —— 再提交一次不会重复记账。
                skipped += 1
                details.append({"row_number": row_number, "result": "skipped_already_imported"})
                continue
            if status != "valid":
                failed += 1
                details.append(
                    {"row_number": row_number, "result": "skipped_invalid",
                     "message": row["error_message"] or ""}
                )
                continue
            raw = json.loads(row["raw_data"])
            try:
                payload = self._normalize(
                    import_type, template, raw, mapping, household, when
                )
            except (ValidationError, KeyError, TypeError, ValueError) as exc:
                failed += 1
                details.append({"row_number": row_number, "result": "failed", "message": str(exc)})
                if not dry_run:
                    self.rows.save(
                        row_id=row["id"], batch_id=batch_id, row_number=row_number,
                        raw_data=row["raw_data"], status="invalid", error_message=str(exc),
                    )
                continue
            if self._is_duplicate(import_type, household_id, payload):
                skipped += 1
                details.append({"row_number": row_number, "result": "skipped_duplicate"})
                if not dry_run:
                    self.rows.save(
                        row_id=row["id"], batch_id=batch_id, row_number=row_number,
                        raw_data=row["raw_data"], status="duplicate",
                        normalized_data=json.dumps(payload, ensure_ascii=False, default=str),
                        error_message="与已有记录重复",
                    )
                continue
            if dry_run:
                imported += 1
                details.append({"row_number": row_number, "result": "would_import"})
                continue
            try:
                with self.db.transaction():  # 每行一个 SAVEPOINT
                    self._write_one(import_type, household_id, payload, when)
            except (ValidationError, MissingDataError, sqlite3.IntegrityError) as exc:
                failed += 1
                details.append({"row_number": row_number, "result": "failed", "message": str(exc)})
                self.rows.save(
                    row_id=row["id"], batch_id=batch_id, row_number=row_number,
                    raw_data=row["raw_data"], status="invalid", error_message=str(exc),
                )
                continue
            imported += 1
            details.append({"row_number": row_number, "result": "imported"})
            self.rows.save(
                row_id=row["id"], batch_id=batch_id, row_number=row_number,
                raw_data=row["raw_data"], status="imported",
                normalized_data=json.dumps(payload, ensure_ascii=False, default=str),
            )
        if not dry_run:
            with self.db.transaction():
                self.batches.save(
                    batch_id,
                    file_name=str(batch["file_name"]),
                    import_type=import_type,
                    status="committed",
                    total_rows=int(batch["total_rows"]),
                    success_rows=imported,
                    error_rows=failed,
                    skipped_rows=skipped,
                )
                self.ledger._audit(
                    "import_batch",
                    batch_id,
                    "commit",
                    after={"imported": imported, "skipped": skipped, "failed": failed},
                    reason=None if not dry_run else "dry run",
                )
            if import_type == "transaction":
                self.ledger.rebuild_holdings(household_id)
        return {
            "batch_id": batch_id,
            "dry_run": dry_run,
            "imported": imported,
            "skipped": skipped,
            "failed": failed,
            "details": details,
        }

    # -- 第五步：Reconcile ---------------------------------------------
    def reconcile(
        self, batch_id: str, household_id: str, expected: Optional[Sequence] = None
    ) -> Dict[str, Any]:
        """导入之后核账：投影和流水对得上吗？现金对得上吗？"""
        batch = self.batches.get(batch_id)
        if batch is None:
            raise MissingDataError("导入批次不存在：%s" % batch_id)
        gaps: List[HoldingGap] = []
        if expected:
            gaps = self.ledger.reconcile_holdings(household_id, expected)
        cash = self.ledger.verify_cash_consistency(household_id)
        return {
            "batch_id": batch_id,
            "holding_gaps": [
                {
                    "asset_id": g.asset_id,
                    "account_id": g.account_id,
                    "projected": str(g.projected_quantity),
                    "expected": str(g.expected_quantity),
                    "detail": g.detail,
                }
                for g in gaps
            ],
            "cash_consistent": bool(cash["ok"]),
            "cash_differences": cash["differences"],
        }

    # -- 内部：把一行变成一个领域对象 ---------------------------------
    def _normalize(
        self,
        import_type: str,
        template: ImportTemplate,
        raw: Dict[str, Any],
        mapping: Dict[str, str],
        household,
        when: date,
    ) -> Dict[str, Any]:
        if import_type == "transaction":
            return self._normalize_transaction(raw, mapping, household, when)
        if import_type == "asset":
            return self._normalize_asset(raw, mapping, household, when)
        if import_type == "valuation":
            return self._normalize_valuation(raw, mapping, household, when)
        raise ValidationError("未知的导入类型：%r" % import_type)

    def _normalize_transaction(
        self, raw: Dict[str, Any], mapping: Dict[str, str], household, when: date
    ) -> Dict[str, Any]:
        raw_date = _pick(raw, mapping, "date")
        if raw_date is None:
            raise ValidationError("缺少日期")
        try:
            tx_date = parse_date(raw_date)
        except Exception:
            raise ValidationError("日期读不懂：%r" % raw_date)
        raw_type = _pick(raw, mapping, "type")
        tx_type = TX_BUY
        if raw_type:
            tx_type = _TX_TYPE_ALIASES.get(raw_type.strip().lower(), "")
            if tx_type == "":
                if raw_type.strip().upper() in TRANSACTION_TYPES:
                    tx_type = raw_type.strip().upper()
                else:
                    raise ValidationError("认不出的交易类型：%r" % raw_type)
        asset = self._resolve_asset(household.id, raw, mapping)
        if asset is None:
            raise ValidationError(
                "找不到对应资产（给了名称/代码：%r / %r）"
                % (_pick(raw, mapping, "name"), _pick(raw, mapping, "symbol"))
            )
        account = self._resolve_account(household.id, _pick(raw, mapping, "account"))
        quantity = _to_decimal(_pick(raw, mapping, "quantity"), "数量")
        price = _to_decimal(_pick(raw, mapping, "price"), "单价")
        amount = _to_decimal(_pick(raw, mapping, "amount"), "金额")
        fee = _to_decimal(_pick(raw, mapping, "fee"), "手续费") or Decimal(0)
        if amount is None:
            if quantity is not None and price is not None:
                amount = quantity * price + fee
            else:
                raise ValidationError("缺少金额（也没有数量×单价可以算）")
        currency = (
            _pick(raw, mapping, "currency") or asset.currency or household.base_currency
        )
        reference = _pick(raw, mapping, "reference")
        tx_id = _stable_id(
            "tx",
            household.id,
            reference or "",
            tx_date.isoformat(),
            tx_type,
            asset.id,
            quantity if quantity is not None else "",
            amount,
        )
        return {
            "id": tx_id,
            "transaction_type": tx_type,
            "transaction_date": tx_date.isoformat(),
            "asset_id": asset.id,
            "account_id": account.id if account else None,
            "quantity": str(quantity) if quantity is not None else None,
            "unit_price": str(price) if price is not None else None,
            "amount": str(amount),
            "fee": str(fee),
            "currency": currency,
            "external_reference": reference,
            "notes": _pick(raw, mapping, "notes"),
        }

    def _normalize_asset(
        self, raw: Dict[str, Any], mapping: Dict[str, str], household, when: date
    ) -> Dict[str, Any]:
        name = _pick(raw, mapping, "name")
        if name is None:
            raise ValidationError("缺少资产名称")
        raw_type = _pick(raw, mapping, "type")
        asset_type = _ASSET_TYPE_ALIASES.get((raw_type or "").strip().lower(), "other")
        symbol = _pick(raw, mapping, "symbol")
        currency = _pick(raw, mapping, "currency") or household.base_currency
        quantity = _to_decimal(_pick(raw, mapping, "quantity"), "数量")
        # 资产本身不一定挂在账户下（房产就是）；但**有持仓**就必须有账户 ——
        # 持仓要挂在某个账户下，"放在哪儿"不能靠猜。
        account = self._resolve_account(
            household.id, _pick(raw, mapping, "account"), strict=quantity is not None
        )
        category = None
        raw_category = _pick(raw, mapping, "category")
        if raw_category:
            category = self.ledger.categories.get_by_code(raw_category.strip().lower())
        cost = _to_decimal(_pick(raw, mapping, "cost"), "成本")
        asset_id = _stable_id("asset", household.id, name, asset_type, currency, symbol or "")
        return {
            "id": asset_id,
            "name": name,
            "asset_type": asset_type,
            "currency": currency,
            "category_id": category.id if category else None,
            "account_id": account.id if account else None,
            "market_symbol": symbol,
            "quantity": str(quantity) if quantity is not None else None,
            "unit_price": str(cost) if cost is not None else None,
            "import_date": when.isoformat(),
            "notes": _pick(raw, mapping, "notes"),
        }

    def _normalize_valuation(
        self, raw: Dict[str, Any], mapping: Dict[str, str], household, when: date
    ) -> Dict[str, Any]:
        asset = self._resolve_asset(household.id, raw, mapping)
        if asset is None:
            raise ValidationError(
                "找不到对应资产（给了名称/代码：%r / %r）"
                % (_pick(raw, mapping, "name"), _pick(raw, mapping, "symbol"))
            )
        raw_date = _pick(raw, mapping, "date")
        val_date = when
        if raw_date:
            try:
                val_date = parse_date(raw_date)
            except Exception:
                raise ValidationError("日期读不懂：%r" % raw_date)
        amount = _to_decimal(_pick(raw, mapping, "amount"), "金额")
        if amount is None:
            raise ValidationError("缺少金额")
        currency = _pick(raw, mapping, "currency") or asset.currency
        method = (_pick(raw, mapping, "method") or "MANUAL").upper()
        if method not in ("MANUAL", "MARKET", "MODEL"):
            raise ValidationError("认不出的估值方式：%r" % method)
        val_id = _stable_id("val", asset.id, val_date.isoformat())
        return {
            "id": val_id,
            "asset_id": asset.id,
            "valuation_date": val_date.isoformat(),
            "amount": str(amount),
            "currency": currency,
            "method": method,
            "notes": _pick(raw, mapping, "notes"),
        }

    # -- 内部：去重与落库 -----------------------------------------------
    def _is_duplicate(
        self, import_type: str, household_id: str, payload: Dict[str, Any]
    ) -> bool:
        if import_type == "transaction":
            return self.ledger.transactions.get(str(payload["id"])) is not None
        if import_type == "asset":
            return self.ledger.assets.get(str(payload["id"])) is not None
        if import_type == "valuation":
            return self.ledger.valuations.get(str(payload["id"])) is not None
        return False

    def _write_one(
        self,
        import_type: str,
        household_id: str,
        payload: Dict[str, Any],
        when: date,
    ) -> None:
        if import_type == "transaction":
            tx = Transaction(
                id=str(payload["id"]),
                household_id=household_id,
                asset_id=str(payload["asset_id"]),
                transaction_type=str(payload["transaction_type"]),
                transaction_date=date.fromisoformat(str(payload["transaction_date"])),
                valid_at=date.fromisoformat(str(payload["transaction_date"])),
                amount=Decimal(str(payload["amount"])),
                currency=str(payload["currency"]),
                account_id=payload.get("account_id"),
                quantity=Decimal(str(payload["quantity"])) if payload.get("quantity") else None,
                unit_price=Decimal(str(payload["unit_price"])) if payload.get("unit_price") else None,
                fee=Decimal(str(payload.get("fee") or 0)),
                external_reference=payload.get("external_reference"),
                notes=payload.get("notes"),
            )
            self.ledger.record_transaction(tx, rebuild=False)
            return
        if import_type == "asset":
            asset = self.ledger.create_asset(
                household_id=household_id,
                name=str(payload["name"]),
                asset_type=str(payload["asset_type"]),
                currency=str(payload["currency"]),
                category_id=payload.get("category_id"),
                account_id=payload.get("account_id"),
                market_symbol=payload.get("market_symbol"),
                asset_id=str(payload["id"]),
            )
            quantity = payload.get("quantity")
            if quantity:
                # 建仓基线：记成**导入当天**的一笔买入。
                # V1.0 不重建导入日之前的历史（用户 2026-11-30 拍板）。
                unit_price = payload.get("unit_price")
                cost_note = "建仓基线（成本未知）" if unit_price is None else "建仓基线"
                tx = Transaction(
                    id=_stable_id("tx", household_id, "opening", asset.id),
                    household_id=household_id,
                    asset_id=asset.id,
                    transaction_type=TX_BUY,
                    transaction_date=when,
                    valid_at=when,
                    amount=(Decimal(str(quantity)) * Decimal(str(unit_price)))
                    if unit_price is not None
                    else Decimal(0),
                    currency=asset.currency,
                    account_id=asset.account_id,
                    quantity=Decimal(str(quantity)),
                    unit_price=Decimal(str(unit_price)) if unit_price is not None else None,
                    external_reference="opening:%s" % asset.id,
                    notes=cost_note,
                )
                self.ledger.record_transaction(tx, rebuild=False)
            return
        if import_type == "valuation":
            valuation = Valuation(
                id=str(payload["id"]),
                asset_id=str(payload["asset_id"]),
                valuation_date=date.fromisoformat(str(payload["valuation_date"])),
                amount=Decimal(str(payload["amount"])),
                currency=str(payload["currency"]),
                method=str(payload["method"]),
                notes=payload.get("notes"),
            )
            self.ledger.record_valuation(valuation)
            return
        raise ValidationError("未知的导入类型：%r" % import_type)

    # -- 内部：解析名字 -------------------------------------------------
    def _resolve_asset(
        self, household_id: str, raw: Dict[str, Any], mapping: Dict[str, str]
    ) -> Optional[Asset]:
        symbol = _pick(raw, mapping, "symbol")
        name = _pick(raw, mapping, "name")
        if symbol:
            for asset in self.ledger.assets.list_by_household(household_id):
                if asset.market_symbol and asset.market_symbol.lower() == symbol.lower():
                    return asset
        if name:
            for asset in self.ledger.assets.list_by_household(household_id):
                if asset.name == name:
                    return asset
        return None

    def _resolve_account(
        self, household_id: str, reference: Optional[str], strict: bool = True
    ) -> Optional[Account]:
        """找到这一行属于哪个账户。

        * 给了账户名/账户 id → 按 id、再按名字找；找不到就报错（不猜）。
        * 没给 → 这个家庭**只有一个**账户时就用它；多于一个就报错，
          因为"到底放哪儿"是用户才知道的事，我们替他猜就是替他编数据。
          ``strict=False`` 时（资产可以不挂账户）返回 ``None``。
        """
        accounts = self.ledger.accounts.list_by_household(household_id)
        if reference:
            for acct in accounts:
                if acct.id == reference:
                    return acct
            for acct in accounts:
                if acct.name.lower() == reference.lower():
                    return acct
            raise ValidationError("账户不存在：%r" % reference)
        if not strict:
            return None
        if len(accounts) == 1:
            return accounts[0]
        if not accounts:
            raise ValidationError("这一行没有账户，而这个家庭还没有建任何账户")
        raise ValidationError(
            "这一行没有账户，而这个家庭有 %d 个账户，无法确定是哪一个" % len(accounts)
        )
        raise ValidationError("账户不存在：%r" % reference)
