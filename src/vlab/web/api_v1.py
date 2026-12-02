# -*- coding: utf-8 -*-
"""/api/v1 —— 账本接口层（前后端分离的后端一半）。

这一层只干三件事
--------------
1. 把 HTTP 请求翻译成应用层调用（``vlab.application.*``）；
2. 把结果翻译成 JSON —— **金额一律用字符串**（``Decimal`` 不能直接
   JSON 化，而且字符串保得住精度）；
3. 出错时给出**稳定的错误码**，前端靠它分支，不必去解析中文报错。

它**不算**任何业务数字：净资产、归因、双时间轴一律走
:mod:`vlab.application.wealth` 与 :mod:`vlab.domains.wealth`。
它也**不写裸 SQL** —— 数据只从仓储层取
（``docs/architecture/MODULE_BOUNDARIES.md`` 的 B8）。

统一约定
--------
* 成功：``{"ok": true, ...业务字段}``
* 失败：``{"ok": false, "error": {"code": "...", "message": "..."}}``
* 金额：**字符串**（``"1234.56"``），绝不转成 float。
* 写操作（POST）：必须带请求头 ``X-VLAB-Token``（本地令牌）。

错误码
------
``invalid_request`` / ``not_found`` / ``unauthorized`` / ``forbidden`` /
``conflict`` / ``not_implemented`` / ``internal_error``
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs

from vlab.application.imports import ImportService
from vlab.application.ledger import LedgerService, new_id
from vlab.application.wealth import WealthService
from vlab.core.errors import MissingDataError, ValidationError, VlabError
from vlab.domains.liabilities.models import Liability, LiabilitySnapshot
from vlab.domains.valuation.models import Valuation
from vlab.infrastructure.database.connection import DEFAULT_FILENAME, Database
from vlab.infrastructure.database.repositories import (
    AccountRepository,
    AssetRepository,
    CashFlowRepository,
    HouseholdRepository,
    ImportBatchRepository,
    ImportRowRepository,
    LiabilityRepository,
    LiabilitySnapshotRepository,
    TransactionRepository,
    ValuationRepository,
    WealthSnapshotRepository,
)

__all__ = [
    "API_PREFIX",
    "ApiError",
    "ApiRouter",
    "Context",
    "Request",
    "Response",
    "ERROR_INVALID_REQUEST",
    "ERROR_NOT_FOUND",
    "ERROR_UNAUTHORIZED",
    "ERROR_FORBIDDEN",
    "ERROR_CONFLICT",
    "ERROR_NOT_IMPLEMENTED",
    "ERROR_INTERNAL",
]

#: 命名空间前缀。所有新端点都挂在它下面，老路由一个都不动。
API_PREFIX = "/api/v1"

#: 稳定错误码 —— 前端按它分支，不去解析 message。
ERROR_INVALID_REQUEST = "invalid_request"
ERROR_NOT_FOUND = "not_found"
ERROR_UNAUTHORIZED = "unauthorized"
ERROR_FORBIDDEN = "forbidden"
ERROR_CONFLICT = "conflict"
ERROR_NOT_IMPLEMENTED = "not_implemented"
ERROR_INTERNAL = "internal_error"

#: 写操作要的请求头。
TOKEN_HEADER = "X-VLAB-Token"

#: 这些 **GET** 端点也要令牌。
#:
#: 它们是「一次性把整个账本倒出来」的操作（导出备份），跟写操作一样敏感 ——
#: 拿到它就等于拿到全部财务历史。普通的读接口仍然开放：面板要能打开就
#: 跑起来，不该逼用户先拿令牌。
TOKEN_PROTECTED_GET = frozenset({
    "/api/v1/backup/export",
})

#: 打开数据库时的锁：多线程同时第一次打开会一起去跑迁移，
#: 那会撞车（"table already exists"）。串行化一下就没事了。
_DB_OPEN_LOCK = threading.Lock()


class ApiError(Exception):
    """接口层自己造的错误：带 HTTP 状态码与稳定错误码。"""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class RawResponse:
    """不是 JSON 的响应（目前只有备份导出用得上）。

    ``headers`` 里的额外头（例如 ``Content-Disposition``）由调用方
    原样带出去。
    """

    def __init__(self, status: int, raw: bytes, content_type: str,
                 headers: Optional[Dict[str, str]] = None):
        self.status = status
        self.raw = raw
        self.content_type = content_type
        self.headers = headers or {}


class Response:
    """一次 ``/api/v1`` 调用的结果。"""

    def __init__(self, status: int, payload: Optional[Dict[str, Any]] = None,
                 raw: Optional[bytes] = None,
                 content_type: str = "application/json; charset=utf-8",
                 headers: Optional[Dict[str, str]] = None):
        self.status = status
        self.payload = payload
        self.raw = raw
        self.content_type = content_type
        self.headers = headers or {}

    def body_bytes(self) -> bytes:
        if self.raw is not None:
            return self.raw
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


# -- 小工具 ---------------------------------------------------------------

def _money(value: Any) -> Optional[str]:
    """金额 → 定点十进制字符串。

    ``None`` 保持 ``None``（JSON ``null``）—— **未估值不等于 0**，
    把没估过的东西写成 0 就是在说谎。
    """
    if value is None:
        return None
    return format(Decimal(str(value)), "f")


def _iso(value: Any) -> Optional[str]:
    """日期/时间 → ISO 8601 字符串。"""
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _plain(value: Any) -> Any:
    """把领域对象（dataclass）变成能 JSON 化的结构。

    金额保持字符串，日期保持 ISO 字符串 —— 备份文件里不能出现
    ``1E+3`` 这种读回来还得再解析一次的写法。
    """
    if isinstance(value, Decimal):
        return _money(value)
    if isinstance(value, (date, datetime)):
        return _iso(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {k: _plain(v) for k, v in asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in value]
    return value


def _parse_date(value: Optional[str], field: str) -> Optional[date]:
    """把 ``YYYY-MM-DD`` 解析成日期；不合法就 400。"""
    if value is None or value == "":
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ApiError(400, ERROR_INVALID_REQUEST,
                       "%s 必须是 YYYY-MM-DD，收到的是 %r" % (field, value))


def _parse_decimal(value: Any, field: str,
                   required: bool = True) -> Optional[Decimal]:
    """把请求里的金额解析成 ``Decimal``；不合法就 400。"""
    if value is None or value == "":
        if required:
            raise ApiError(400, ERROR_INVALID_REQUEST, "缺少字段：%s" % field)
        return None
    if isinstance(value, bool):
        raise ApiError(400, ERROR_INVALID_REQUEST, "%s 不能是布尔值" % field)
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ApiError(400, ERROR_INVALID_REQUEST,
                       "%s 不是合法数字：%r" % (field, value))


def _ratio(value: Any, field: str, default: str = "1") -> Decimal:
    """份额（ownership_ratio / owner_ratio）：0 与 1 之间。"""
    if value is None or value == "":
        return Decimal(default)
    ratio = _parse_decimal(value, field)
    assert ratio is not None
    if ratio < 0 or ratio > 1:
        raise ApiError(400, ERROR_INVALID_REQUEST,
                       "%s 必须在 0 与 1 之间，收到的是 %s" % (field, ratio))
    return ratio


def _str_field(body: Dict[str, Any], field: str,
               required: bool = True) -> Optional[str]:
    value = body.get(field)
    if value is None or (isinstance(value, str) and value.strip() == ""):
        if required:
            raise ApiError(400, ERROR_INVALID_REQUEST, "缺少字段：%s" % field)
        return None
    if not isinstance(value, str):
        raise ApiError(400, ERROR_INVALID_REQUEST, "%s 必须是字符串" % field)
    return value.strip()


# -- 请求 / 上下文 ---------------------------------------------------------

class Request:
    """一次请求的原始材料（不做任何加工）。"""

    def __init__(self, method: str, path: str, query: Dict[str, List[str]],
                 headers: Any, body: bytes, client_address: str = ""):
        self.method = method
        self.path = path
        self.query = query
        self.headers = headers
        self.body = body or b""
        #: 对端地址（IP 字符串）。空串 = 不是从网络来的（进程内直调）。
        self.client_address = client_address or ""

    @property
    def is_loopback(self) -> bool:
        """对端是不是本机。

        空串也算本机 —— 那表示根本没有网络对端（测试里直接调 router）。
        """
        addr = self.client_address.strip().lower()
        if not addr:
            return True
        if addr in ("localhost", "::1", "0:0:0:0:0:0:0:1"):
            return True
        return addr.startswith("127.")

    def header(self, name: str, default: str = "") -> str:
        value = self.headers.get(name)
        return default if value is None else value

    def param(self, name: str, default: Optional[str] = None) -> Optional[str]:
        values = self.query.get(name) or []
        return values[0] if values else default

    def require_param(self, name: str) -> str:
        value = self.param(name)
        if value is None or value == "":
            raise ApiError(400, ERROR_INVALID_REQUEST,
                           "缺少查询参数：%s" % name)
        return value

    def json_body(self) -> Dict[str, Any]:
        if not self.body.strip():
            return {}
        try:
            obj = json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, ERROR_INVALID_REQUEST,
                           "请求体不是合法 JSON：%s" % exc)
        if not isinstance(obj, dict):
            raise ApiError(400, ERROR_INVALID_REQUEST,
                           "请求体必须是一个 JSON 对象")
        return obj

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class Context:
    """一次请求里用到的应用层依赖。

    **数据库是惰性打开的**：老路由（``/api/report`` 之类）一次数据库
    都不碰，所以账本库坏了也不影响面板照常打开。真正用到 ``/api/v1``
    时才开库 + 跑迁移；开不出来就在那一次请求里报 500。

    连接是**每线程一个**：面板服务是 ``ThreadingHTTPServer``，
    而 SQLite 的连接默认只能被创建它的那个线程用（``check_same_thread``）。
    每线程各开一个连接指向同一个文件，是最省事也最不容易出错的办法。
    """

    def __init__(self, db_path: str = DEFAULT_FILENAME,
                 database: Optional[Database] = None,
                 token: str = "", data_dir: str = "",
                 token_provider: Optional[Callable[[], str]] = None):
        self.db_path = db_path
        self.data_dir = data_dir
        self._database = database
        self._token = token
        self._token_provider = token_provider
        self._local = threading.local()
        self._migrated = False

    # -- 令牌 ------------------------------------------------------------
    @property
    def token(self) -> str:
        if self._token_provider is not None:
            return self._token_provider() or ""
        return self._token

    # -- 数据库 ----------------------------------------------------------
    def database(self) -> Database:
        if self._database is not None:
            return self._database
        db = getattr(self._local, "db", None)
        if db is None:
            db = Database(self.db_path)
            with _DB_OPEN_LOCK:
                # 迁移只跑一次。迁移本身是幂等的，但每个请求线程都去查
                # 一遍 ``schema_migrations`` 纯属浪费 —— 而且这个锁还
                # 顺带保证了"别的线程开连接时，表已经建好了"。
                if not self._migrated:
                    db.migrate()
                    self._migrated = True
            self._local.db = db
        return db

    def conn(self) -> sqlite3.Connection:
        return self.database().connection

    # -- 应用层服务 ------------------------------------------------------
    def ledger(self) -> LedgerService:
        return LedgerService(self.database())

    def wealth(self) -> WealthService:
        return WealthService(self.database())

    def imports(self) -> ImportService:
        return ImportService(self.database(), self.ledger())


# -- 载荷 -----------------------------------------------------------------

def _household_payload(hh: Any) -> Dict[str, Any]:
    return {
        "id": hh.id,
        "name": hh.name,
        "base_currency": hh.base_currency,
        "created_at": _iso(hh.created_at),
    }


def _account_payload(acct: Any) -> Dict[str, Any]:
    return {
        "id": acct.id,
        "name": acct.name,
        "type": acct.account_type,
        "currency": acct.currency,
        # 账户本身不做份额拆分 —— 份额记在资产与负债上，
        # 账户默认 100% 属于这个家庭。
        "owner_ratio": "1",
    }


def _valuation_payload(val: Optional[Valuation]) -> Optional[Dict[str, Any]]:
    if val is None:
        return None
    return {
        "id": val.id,
        "valuation_date": _iso(val.valuation_date),
        "amount": _money(val.amount),
        "method": val.method,
        "quality_status": val.quality_status,
        "recorded_at": _iso(val.recorded_at),
        "source_id": val.source_id,
    }


def _asset_payload(asset: Any,
                   valuation: Optional[Valuation]) -> Dict[str, Any]:
    return {
        "id": asset.id,
        "name": asset.name,
        "asset_type": asset.asset_type,
        "currency": asset.currency,
        "ownership_ratio": _money(asset.ownership_ratio),
        "status": asset.status,
        "account_id": asset.account_id,
        "valuation": _valuation_payload(valuation),
    }


def _liability_payload(liability: Any,
                       snapshot: Optional[LiabilitySnapshot]) -> Dict[str, Any]:
    return {
        "id": liability.id,
        "name": liability.name,
        "currency": liability.currency,
        "outstanding_principal": _money(liability.outstanding_principal),
        "original_principal": _money(liability.original_principal),
        # 持有份额：领域模型有、引擎也用（``LiabilityBalance.ownership_ratio``），
        # 这里报的是引擎真正用的那个数。
        "ownership_ratio": _money(liability.ownership_ratio),
        "status": liability.status,
        "latest_snapshot": (None if snapshot is None else {
            "id": snapshot.id,
            "as_of_date": _iso(snapshot.as_of_date),
            "outstanding_principal": _money(snapshot.outstanding_principal),
            "currency": snapshot.currency,
            "source": snapshot.source,
            "recorded_at": _iso(snapshot.recorded_at),
        }),
    }


def _snapshot_payload(snapshot: Any) -> Dict[str, Any]:
    return {
        "id": snapshot.id,
        "as_of": _iso(snapshot.as_of_date),
        "data_revision": snapshot.data_revision,
        "calculation_version": snapshot.calculation_version,
        "net_worth": _money(snapshot.net_worth),
        "total_assets": _money(snapshot.total_assets),
        "total_liabilities": _money(snapshot.total_liabilities),
        "created_at": _iso(snapshot.calculated_at),
    }


# -- 处理器 ----------------------------------------------------------------

def _require_household(ctx: Context, household_id: str) -> Any:
    hh = HouseholdRepository(ctx.conn()).get(household_id)
    if hh is None:
        raise ApiError(404, ERROR_NOT_FOUND, "家庭不存在：%s" % household_id)
    return hh


def _require_asset(ctx: Context, asset_id: str) -> Any:
    asset = AssetRepository(ctx.conn()).get(asset_id)
    if asset is None:
        raise ApiError(404, ERROR_NOT_FOUND, "资产不存在：%s" % asset_id)
    return asset


def _latest_valuation(ctx: Context, asset_id: str) -> Optional[Valuation]:
    """某个资产的最新一条估值（按估值日期，其次按记录时间）。

    这里取的是**最新**的那条；财富引擎选哪条（手工优先于市价）是
    领域层的事，接口层不替它做决定。
    """
    rows = ValuationRepository(ctx.conn()).list_for_asset(asset_id)
    return rows[-1] if rows else None


def handle_health(ctx: Context, request: Request) -> Dict[str, Any]:
    """健康检查：这个服务活着，以及它是什么版本。"""
    from vlab import __version__ as vlab_version

    return {
        "version": vlab_version,
        "api_version": "v1",
        "server_time": time.time(),
    }


def handle_session(ctx: Context, request: Request) -> Dict[str, Any]:
    """同源页面在这里取写操作令牌。

    两道门：

    1. **跨源页面取不到** —— 跨源请求**不会**收到 CORS 头，浏览器自己就
       把响应拦下了（见 ``server.py`` 的同源判定）。
    2. **非本机也取不到** —— 请求不是从回环地址来的（``--host 0.0.0.0``
       时局域网里的其它机器），直接 403。CORS 只挡浏览器，挡不住 curl；
       真正把写权限按在**这台机器**上的是这条。
    """
    if not request.is_loopback:
        raise ApiError(403, ERROR_FORBIDDEN,
                       "写操作令牌只发给本机（回环地址）")
    return {
        "token": ctx.token,
        "write_protected": True,
    }


def handle_list_households(ctx: Context, request: Request) -> Dict[str, Any]:
    households = HouseholdRepository(ctx.conn()).list_all()
    return {"households": [_household_payload(h) for h in households]}


def handle_create_household(ctx: Context, request: Request) -> Dict[str, Any]:
    body = request.json_body()
    name = _str_field(body, "name")
    currency = _str_field(body, "base_currency", required=False) or "CNY"
    household = ctx.ledger().create_household(name=name, base_currency=currency)
    return {"household": _household_payload(household)}


def handle_list_accounts(ctx: Context, request: Request) -> Dict[str, Any]:
    household_id = request.require_param("household_id")
    _require_household(ctx, household_id)
    accounts = AccountRepository(ctx.conn()).list_by_household(household_id)
    return {"accounts": [_account_payload(a) for a in accounts]}


def handle_create_account(ctx: Context, request: Request) -> Dict[str, Any]:
    body = request.json_body()
    household_id = _str_field(body, "household_id")
    assert household_id is not None
    household = _require_household(ctx, household_id)
    name = _str_field(body, "name")
    account_type = _str_field(body, "type")
    currency = _str_field(body, "currency", required=False) or household.base_currency
    assert name is not None and account_type is not None
    account = ctx.ledger().create_account(
        household_id=household_id, name=name, account_type=account_type,
        currency=currency,
        institution=_str_field(body, "institution", required=False))
    return {"account": _account_payload(account)}


def handle_list_assets(ctx: Context, request: Request) -> Dict[str, Any]:
    household_id = request.require_param("household_id")
    _require_household(ctx, household_id)
    assets = AssetRepository(ctx.conn()).list_by_household(household_id)
    payloads = []
    for asset in assets:
        payloads.append(_asset_payload(asset, _latest_valuation(ctx, asset.id)))
    return {"assets": payloads}


def handle_create_asset(ctx: Context, request: Request) -> Dict[str, Any]:
    body = request.json_body()
    household_id = _str_field(body, "household_id")
    assert household_id is not None
    household = _require_household(ctx, household_id)
    name = _str_field(body, "name")
    asset_type = _str_field(body, "asset_type")
    currency = _str_field(body, "currency", required=False) or household.base_currency
    assert name is not None and asset_type is not None
    asset = ctx.ledger().create_asset(
        household_id=household_id,
        name=name,
        asset_type=asset_type,
        currency=currency,
        account_id=_str_field(body, "account_id", required=False),
        ownership_ratio=_ratio(body.get("ownership_ratio"), "ownership_ratio"),
        valuation_method=_str_field(body, "valuation_method",
                                    required=False) or "MANUAL",
    )
    return {"asset": _asset_payload(asset, None)}


def handle_list_valuations(ctx: Context, request: Request,
                           asset_id: str) -> Dict[str, Any]:
    _require_asset(ctx, asset_id)
    rows = ValuationRepository(ctx.conn()).list_for_asset(asset_id)
    return {"valuations": [_valuation_payload(v) for v in rows]}


def handle_create_valuation(ctx: Context, request: Request,
                            asset_id: str) -> Dict[str, Any]:
    asset = _require_asset(ctx, asset_id)
    body = request.json_body()
    valuation_date = _parse_date(_str_field(body, "valuation_date"), "valuation_date")
    assert valuation_date is not None
    amount = _parse_decimal(body.get("amount"), "amount")
    assert amount is not None
    valuation = Valuation(
        id=new_id("val"),
        asset_id=asset.id,
        valuation_date=valuation_date,
        amount=amount,
        currency=asset.currency,
        method=_str_field(body, "method", required=False) or "MANUAL",
        source_id=_str_field(body, "source_id", required=False),
    )
    saved = ctx.ledger().record_valuation(valuation)
    return {"valuation": _valuation_payload(saved)}


def handle_list_liabilities(ctx: Context, request: Request) -> Dict[str, Any]:
    household_id = request.require_param("household_id")
    _require_household(ctx, household_id)
    liabilities = LiabilityRepository(ctx.conn()).list_by_household(household_id)
    snapshots = LiabilitySnapshotRepository(ctx.conn())
    payloads = []
    for liability in liabilities:
        payloads.append(_liability_payload(liability,
                                          snapshots.latest(liability.id)))
    return {"liabilities": payloads}


def handle_create_liability(ctx: Context, request: Request) -> Dict[str, Any]:
    body = request.json_body()
    household_id = _str_field(body, "household_id")
    assert household_id is not None
    household = _require_household(ctx, household_id)
    name = _str_field(body, "name")
    currency = _str_field(body, "currency", required=False) or household.base_currency
    outstanding = _parse_decimal(body.get("outstanding_principal"),
                                 "outstanding_principal")
    original = _parse_decimal(body.get("original_principal"),
                               "original_principal", required=False)
    assert name is not None and outstanding is not None
    # 负债的持有份额：联名房贷只算我这一部分（跟资产侧同一套口径）。
    ratio = _ratio(body.get("ownership_ratio"), "ownership_ratio")
    liability = Liability(
        id=new_id("liab"),
        household_id=household_id,
        name=name,
        liability_type=_str_field(body, "liability_type",
                                  required=False) or "other",
        currency=currency,
        original_principal=original if original is not None else outstanding,
        outstanding_principal=outstanding,
        ownership_ratio=ratio,
        account_id=_str_field(body, "account_id", required=False),
    )
    saved = ctx.ledger().record_liability(liability)
    return {"liability": _liability_payload(saved, None)}


def handle_wealth_overview(ctx: Context, request: Request) -> Dict[str, Any]:
    """净资产总览。数字全部来自 :class:`WealthService`，这里不重算。"""
    household_id = request.require_param("household_id")
    _require_household(ctx, household_id)
    as_of = _parse_date(request.param("as_of"), "as_of") or date.today()
    service = ctx.wealth()
    payload = service.payload(household_id, as_of)
    inputs = service.valuation_input(household_id, as_of)
    revision = service.data_revision(inputs, household_id)
    return {
        "as_of": as_of.isoformat(),
        "base_currency": payload["base_currency"],
        "total_assets": payload["total_assets"],
        "total_liabilities": payload["total_liabilities"],
        "net_worth": payload["net_worth"],
        "unvalued": payload["unvalued"],
        "data_revision": revision,
        "cash_reconciliation": payload["cash_reconciliation"],
    }


def handle_wealth_balance_sheet(ctx: Context, request: Request) -> Dict[str, Any]:
    """完整资产负债表：``balance_sheet_payload`` 的形状，一个字都没改。"""
    household_id = request.require_param("household_id")
    _require_household(ctx, household_id)
    as_of = _parse_date(request.param("as_of"), "as_of") or date.today()
    payload = ctx.wealth().payload(household_id, as_of)
    payload["as_of"] = as_of.isoformat()
    return payload


def handle_wealth_history(ctx: Context, request: Request) -> Dict[str, Any]:
    household_id = request.require_param("household_id")
    _require_household(ctx, household_id)
    snapshots = WealthSnapshotRepository(ctx.conn()).list_by_household(household_id)
    return {"snapshots": [_snapshot_payload(s) for s in snapshots]}


def handle_list_snapshots(ctx: Context, request: Request) -> Dict[str, Any]:
    return handle_wealth_history(ctx, request)


def handle_create_snapshot(ctx: Context, request: Request) -> Dict[str, Any]:
    body = request.json_body()
    household_id = _str_field(body, "household_id")
    assert household_id is not None
    _require_household(ctx, household_id)
    as_of = _parse_date(_str_field(body, "as_of", required=False), "as_of") \
        or date.today()
    snapshot = ctx.wealth().snapshot(household_id, as_of)
    return {"snapshot": _snapshot_payload(snapshot)}


def _csv_rows(text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """CSV 文本 → (行, 表头)。

    表头取第一行；每行的值按表头对齐，缺列补空串。
    """
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    records = [row for row in reader if any((cell or "").strip() for cell in row)]
    if not records:
        raise ApiError(400, ERROR_INVALID_REQUEST, "CSV 是空的")
    headers = [(cell or "").strip() for cell in records[0]]
    rows = []
    for record in records[1:]:
        row = {}
        for index, header in enumerate(headers):
            row[header] = record[index] if index < len(record) else ""
        rows.append(row)
    return rows, headers


def handle_import_preview(ctx: Context, request: Request) -> Dict[str, Any]:
    """导入预览：暂存 → 校验 → 预览，**不写业务表**。

    请求可以是 CSV 原文（``Content-Type: text/csv``），也可以是
    ``{"file_name", "import_type", "rows"}``。两种都要给
    ``household_id`` —— 归属校验与重复校验都得有一个家庭。
    """
    content_type = request.header("Content-Type", "")
    household_id = request.param("household_id")
    if "text/csv" in content_type.lower():
        text = request.text()
        rows, headers = _csv_rows(text)
        file_name = request.param("file_name") or "upload.csv"
        import_type = request.param("import_type") or "transaction"
    else:
        body = request.json_body()
        household_id = household_id or body.get("household_id")
        file_name = body.get("file_name") or "upload.csv"
        import_type = body.get("import_type") or "transaction"
        raw_rows = body.get("rows")
        if not isinstance(raw_rows, list):
            raise ApiError(400, ERROR_INVALID_REQUEST,
                           "rows 必须是一个数组（每行一个对象）")
        rows = []
        headers = []
        for index, raw in enumerate(raw_rows):
            if not isinstance(raw, dict):
                raise ApiError(400, ERROR_INVALID_REQUEST,
                               "第 %d 行不是对象" % (index + 1))
            rows.append({str(k): v for k, v in raw.items()})
            for key in raw:
                if key not in headers:
                    headers.append(str(key))
    if not household_id:
        raise ApiError(400, ERROR_INVALID_REQUEST,
                       "imports/preview 需要 household_id："
                       "校验与重复判定都要一个家庭")
    _require_household(ctx, household_id)

    service = ctx.imports()
    staged = service.stage(str(file_name), str(import_type), rows)
    batch_id = staged["batch_id"]
    validated = service.validate(batch_id, household_id)
    preview = service.preview(batch_id)
    return {
        "batch_id": batch_id,
        "detected_mapping": staged["detected_mapping"],
        "headers": staged.get("headers") or headers,
        "summary": {
            "total_rows": staged["total_rows"],
            "counts": validated["counts"],
            "problem_count": preview.get("problem_count", 0),
            "status": preview.get("status"),
        },
        "rows": preview.get("sample", []),
        "errors": validated.get("problems", []),
    }


def handle_import_commit(ctx: Context, request: Request) -> Dict[str, Any]:
    body = request.json_body()
    batch_id = _str_field(body, "batch_id")
    household_id = _str_field(body, "household_id")
    assert batch_id is not None and household_id is not None
    _require_household(ctx, household_id)
    result = ctx.imports().commit(batch_id, household_id)
    return {
        "batch_id": result.get("batch_id", batch_id),
        "imported": int(result.get("imported", 0)),
        "failed": int(result.get("failed", 0)),
        "skipped": int(result.get("skipped", 0)),
        "details": result.get("details", []),
    }


def handle_import_get(ctx: Context, request: Request,
                      batch_id: str) -> Dict[str, Any]:
    batch = ImportBatchRepository(ctx.conn()).get(batch_id)
    if batch is None:
        raise ApiError(404, ERROR_NOT_FOUND, "导入批次不存在：%s" % batch_id)
    raw_rows = ImportRowRepository(ctx.conn()).list_for_batch(batch_id)
    rows = []
    errors = []
    for raw in raw_rows:
        data = _decode_json(raw.get("raw_data"))
        normalized = _decode_json(raw.get("normalized_data"))
        status = raw.get("status")
        rows.append({
            "row_number": int(raw.get("row_number") or 0),
            "status": status,
            "data": data,
            "normalized": normalized,
            "message": raw.get("error_message"),
        })
        if status and status not in ("valid", "pending"):
            errors.append({
                "row_number": int(raw.get("row_number") or 0),
                "status": status,
                "message": raw.get("error_message"),
            })
    return {
        "batch": {
            "id": batch.get("id"),
            "file_name": batch.get("file_name"),
            "import_type": batch.get("import_type"),
            "status": batch.get("status"),
            "total_rows": batch.get("total_rows"),
            "success_rows": batch.get("success_rows"),
            "error_rows": batch.get("error_rows"),
            "skipped_rows": batch.get("skipped_rows"),
            "created_at": batch.get("created_at"),
            "committed_at": batch.get("committed_at"),
        },
        "rows": rows,
        "errors": errors,
    }


def _decode_json(text: Any) -> Any:
    if text is None or text == "":
        return None
    if isinstance(text, (dict, list)):
        return text
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


def _market_code_map() -> Dict[str, Tuple[str, str]]:
    """缓存文件名 → (代码, 中文名)。

    缓存文件名是代码把 ``:`` 与 ``.`` 换成 ``_``（见
    ``vlab.engine.load_series``），所以这里反着查回来。
    """
    try:
        from vlab.engine import NAME, UNIVERSE
    except Exception:  # pragma: no cover - 引擎不可用时只报文件名
        return {}
    mapping = {}
    for entry in UNIVERSE:
        code = entry[0]
        key = code.replace(":", "_").replace(".", "_")
        mapping[key] = (code, NAME.get(code, code))
    return mapping


def handle_market_status(ctx: Context, request: Request) -> Dict[str, Any]:
    """本地行情缓存的状态。**不联网** —— 只看 ``data/`` 目录里有什么。"""
    data_dir = ctx.data_dir
    if not data_dir or not os.path.isdir(data_dir):
        return {"rows": []}
    codes = _market_code_map()
    rows = []
    for name in sorted(os.listdir(data_dir)):
        if not name.endswith(".json") or name.endswith("_meta.json"):
            continue
        stem = name[:-len(".json")]
        code, label = codes.get(stem, (stem, stem))
        last_date = None
        count = 0
        try:
            with open(os.path.join(data_dir, name), encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            payload = None
        if isinstance(payload, list):
            count = len(payload)
            for item in reversed(payload):
                if isinstance(item, dict) and item.get("d"):
                    last_date = item["d"]
                    break
        rows.append({
            "code": code,
            "name": label,
            "last_date": last_date,
            "rows": count,
        })
    return {"rows": rows}


def _fetch_quote(code: str, data_dir: str) -> Dict[str, Any]:
    """抓一个标的的行情（后台线程里调用；测试可以替换它）。"""
    from vlab import datasource

    rows, outcome = datasource.fetch_with_outcome(code, data_dir, force=True)
    return {
        "code": code,
        "rows": len(rows),
        "written": bool(getattr(outcome, "written", False)),
        "reason": getattr(outcome, "reason", None),
    }


def handle_market_refresh(ctx: Context, request: Request) -> Dict[str, Any]:
    """后台刷新行情（跟 ``/api/rebuild`` 一个做法：立刻返回，慢慢抓）。"""
    body = request.json_body()
    codes = body.get("codes")
    if not isinstance(codes, list) or not codes:
        raise ApiError(400, ERROR_INVALID_REQUEST,
                       "codes 必须是一个非空的代码数组")
    cleaned = []
    from vlab import datasource

    for code in codes:
        if not isinstance(code, str) or not code.strip():
            raise ApiError(400, ERROR_INVALID_REQUEST,
                           "codes 里只能是非空的字符串")
        code = code.strip()
        # 代码会变成落盘的文件名 —— 先按字符白名单筛一遍，
        # 别让带 ``/`` 的代码有机会跑到 ``data/`` 外面去。
        try:
            datasource.cache_key(code)
        except ValueError as exc:
            raise ApiError(400, ERROR_INVALID_REQUEST,
                           "行情代码不合法：%s（%s）" % (code, exc))
        cleaned.append(code)
    data_dir = ctx.data_dir

    def work():
        for code in cleaned:
            try:
                _fetch_quote(code, data_dir)
            except Exception as exc:  # pragma: no cover - 后台线程
                print("market refresh failed:", code, exc)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return {"started": True, "codes": cleaned}


def handle_backup_export(ctx: Context, request: Request) -> Any:
    """导出账本备份（JSON 附件）。

    只导**账本**（家庭/账户/资产/估值/负债/快照/流水），
    不导行情缓存 —— 那个是下载来的，不属于账。
    """
    household_id = request.param("household_id")
    conn = ctx.conn()
    households = HouseholdRepository(conn).list_all()
    if household_id:
        _require_household(ctx, household_id)
        households = [h for h in households if h.id == household_id]
    accounts = AccountRepository(conn)
    assets = AssetRepository(conn)
    valuations = ValuationRepository(conn)
    liabilities = LiabilityRepository(conn)
    snapshots = LiabilitySnapshotRepository(conn)
    wealth = WealthSnapshotRepository(conn)
    transactions = TransactionRepository(conn)
    cash_flows = CashFlowRepository(conn)

    payload = {
        "exported_at": _iso(datetime.now()),
        "api_version": "v1",
        # 只报**文件名**，不报绝对路径 —— 导出文件是要往外发的，
        # 里面不该夹带这台机器的目录结构。
        "database": os.path.basename(ctx.db_path),
        "households": [_plain(h) for h in households],
        "accounts": [],
        "assets": [],
        "valuations": [],
        "liabilities": [],
        "liability_snapshots": [],
        "transactions": [],
        "cash_flows": [],
        "wealth_snapshots": [],
    }
    for household in households:
        payload["accounts"] += [_plain(a) for a in
                                accounts.list_by_household(household.id)]
        for asset in assets.list_by_household(household.id):
            payload["assets"].append(_plain(asset))
            payload["valuations"] += [_plain(v) for v in
                                      valuations.list_for_asset(asset.id)]
        for liability in liabilities.list_by_household(household.id):
            payload["liabilities"].append(_plain(liability))
            payload["liability_snapshots"] += [
                _plain(s) for s in snapshots.list_for_liability(liability.id)]
        payload["transactions"] += [_plain(t) for t in
                                    transactions.list_by_household(household.id)]
        payload["cash_flows"] += [_plain(f) for f in
                                  cash_flows.list_by_household(household.id)]
        payload["wealth_snapshots"] += [_plain(s) for s in
                                        wealth.list_by_household(household.id)]

    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    filename = "vlab-backup-%s.json" % time.strftime("%Y%m%d-%H%M%S")
    return RawResponse(200, raw, "application/json; charset=utf-8", {
        "Content-Disposition": 'attachment; filename="%s"' % filename,
    })


# -- 路由表 ----------------------------------------------------------------

#: (方法, 路径正则, 处理器名)。**顺序有意义**：具体路径排在模板路径前面。
ROUTES: List[Tuple[str, str, str]] = [
    ("GET", r"^/api/v1/health$", "handle_health"),
    ("GET", r"^/api/v1/session$", "handle_session"),
    ("GET", r"^/api/v1/households$", "handle_list_households"),
    ("POST", r"^/api/v1/households$", "handle_create_household"),
    ("GET", r"^/api/v1/accounts$", "handle_list_accounts"),
    ("POST", r"^/api/v1/accounts$", "handle_create_account"),
    ("GET", r"^/api/v1/assets$", "handle_list_assets"),
    ("POST", r"^/api/v1/assets$", "handle_create_asset"),
    ("GET", r"^/api/v1/assets/(?P<asset_id>[^/]+)/valuations$",
     "handle_list_valuations"),
    ("POST", r"^/api/v1/assets/(?P<asset_id>[^/]+)/valuations$",
     "handle_create_valuation"),
    ("GET", r"^/api/v1/liabilities$", "handle_list_liabilities"),
    ("POST", r"^/api/v1/liabilities$", "handle_create_liability"),
    ("GET", r"^/api/v1/wealth/overview$", "handle_wealth_overview"),
    ("GET", r"^/api/v1/wealth/balance-sheet$", "handle_wealth_balance_sheet"),
    ("GET", r"^/api/v1/wealth/history$", "handle_wealth_history"),
    ("GET", r"^/api/v1/wealth/snapshots$", "handle_list_snapshots"),
    ("POST", r"^/api/v1/wealth/snapshots$", "handle_create_snapshot"),
    ("POST", r"^/api/v1/imports/preview$", "handle_import_preview"),
    ("POST", r"^/api/v1/imports/commit$", "handle_import_commit"),
    ("GET", r"^/api/v1/imports/(?P<batch_id>[^/]+)$", "handle_import_get"),
    ("GET", r"^/api/v1/market-data/status$", "handle_market_status"),
    ("POST", r"^/api/v1/market-data/refresh$", "handle_market_refresh"),
    ("GET", r"^/api/v1/backup/export$", "handle_backup_export"),
]

_COMPILED_ROUTES = [
    (method, re.compile(pattern), name) for method, pattern, name in ROUTES
]


class ApiRouter:
    """把 (方法, 路径) 映射到处理器，并把异常翻译成错误码。

    错误码的分工：

    * ``invalid_request`` —— 参数缺失或非法（400 / 422）；
    * ``not_found`` —— 对象不存在（404）；
    * ``unauthorized`` —— 写操作没带对令牌（401）；
    * ``internal_error`` —— 数据库不可用或别的意外（500）。
    """

    def __init__(self, context: Context):
        self.context = context

    # -- 令牌 ------------------------------------------------------------
    def check_token(self, request: Request) -> None:
        """写操作要本地令牌。

        令牌从环境变量 ``VLAB_LOCAL_TOKEN`` 来；没设就在启动时随机生成
        一个。它只保护**写**操作：读操作不写库，页面加载不需要令牌。

        例外见 ``TOKEN_PROTECTED_GET``。
        """
        expected = self.context.token
        provided = request.header(TOKEN_HEADER, "")
        if not expected or not provided:
            raise ApiError(401, ERROR_UNAUTHORIZED,
                           "这个操作需要本地令牌：请在 %s 请求头里带上它"
                           % TOKEN_HEADER)
        if not secrets.compare_digest(provided, expected):
            raise ApiError(401, ERROR_UNAUTHORIZED, "本地令牌不对")

    # -- 分发 ------------------------------------------------------------
    def dispatch(self, method: str, path: str,
                 query: Optional[Dict[str, List[str]]] = None,
                 headers: Any = None, body: bytes = b"",
                 client_address: str = "") -> Response:
        request = Request(method, path, query or {}, headers, body, client_address)
        for route_method, pattern, handler_name in _COMPILED_ROUTES:
            match = pattern.match(path)
            if match is None or route_method != method:
                continue
            handler = globals()[handler_name]
            try:
                if method == "POST" or path in TOKEN_PROTECTED_GET:
                    self.check_token(request)
                payload = handler(self.context, request, **match.groupdict())
            except ApiError as exc:
                return self._error(exc.status, exc.code, exc.message)
            except MissingDataError as exc:
                return self._error(404, ERROR_NOT_FOUND, str(exc))
            except ValidationError as exc:
                return self._error(422, ERROR_INVALID_REQUEST, str(exc))
            except VlabError as exc:
                return self._error(400, ERROR_INVALID_REQUEST, str(exc))
            except sqlite3.Error as exc:
                # 数据库坏了 —— **只影响这一个请求**，老路由照常可用。
                return self._error(500, ERROR_INTERNAL,
                                   "数据库不可用：%s" % exc)
            except Exception as exc:
                return self._error(500, ERROR_INTERNAL,
                                   "%s: %s" % (type(exc).__name__, exc))
            if isinstance(payload, RawResponse):
                return Response(payload.status, raw=payload.raw,
                                content_type=payload.content_type,
                                headers=payload.headers)
            body_out = {"ok": True}
            body_out.update(payload)
            return Response(200, body_out)
        return self._error(404, ERROR_NOT_FOUND,
                           "没有这个端点：%s %s" % (method, path))

    @staticmethod
    def _error(status: int, code: str, message: str) -> Response:
        return Response(status, {"ok": False,
                                 "error": {"code": code, "message": message}})


def parse_query(query: str) -> Dict[str, List[str]]:
    """``a=1&b=2`` → ``{"a": ["1"], "b": ["2"]}``（标准库，不加依赖）。"""
    return parse_qs(query or "", keep_blank_values=True)
