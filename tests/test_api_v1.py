# -*- coding: utf-8 -*-
"""/api/v1 的契约测试。

这个文件钉住三件事：

1. **契约** —— 每个端点的成功路径（200 + ``ok:true`` + 关键字段）与
   错误路径（400/401/404 + 稳定错误码）。
2. **老路由没坏** —— ``/healthz``、``/api/report``、``/api/sandbox``
   的语义一个字都没变（``scripts/browser_check.js``、
   ``scripts/backend_check.js``、``scripts/mobile_check.js`` 还依赖它们）。
3. **Phase 6 的三处安全修复** —— 默认只听本机、写操作要本地令牌、
   CORS 不再是 ``*``。

两种数据库，各司其职
--------------------
* **临时目录里的文件库** —— 跑真 HTTP 服务的那些用例。文件库能被多个
  连接（多个线程）同时打开，所以服务线程与测试线程看到的是同一份账。
* **``:memory:`` 库** —— 直接调路由的那些用例。内存库只活在**一个**
  连接里，而 SQLite 的连接默认只能被创建它的那个线程使用
  （``check_same_thread=True``）；要跨线程共享内存库就得动基础设施层，
  接口层的测试不该顺手改别人的地盘。
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from decimal import Decimal
from http.server import ThreadingHTTPServer
from urllib.parse import quote

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab.application.ledger import LedgerService  # noqa: E402
from vlab.application.wealth import WealthService  # noqa: E402
from vlab.domains.liabilities.models import Liability  # noqa: E402
from vlab.domains.valuation.models import Valuation  # noqa: E402
from vlab.infrastructure.database.connection import Database  # noqa: E402
from vlab.web import api_v1  # noqa: E402
from vlab.web.server import DEFAULT_HOST, DashboardHandler  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 测试用的本地写操作令牌。
TOKEN = "test-local-token"

#: 估值日与账本快照日（写死，净资产那笔账要能对上）。
AS_OF = date(2026, 1, 31)

#: 预期净资产 —— 600,000 CNY。为什么是这个数，见 ``build_fixture``。
EXPECTED_NET_WORTH = "600000"

#: 预期总资产 —— 1,000,000 CNY（一条资产，手工估值 100 万，份额 1）。
EXPECTED_TOTAL_ASSETS = "1000000"

#: 预期总负债 —— 400,000 CNY（一条房贷，主表余额 40 万，没有快照）。
EXPECTED_TOTAL_LIABILITIES = "400000"


def build_fixture(ledger: LedgerService) -> dict:
    """搭一套最小但完整的账：家庭 → 账户 → 资产 → 估值 → 负债。

    为什么净资产是 600,000 CNY
    --------------------------
    * **资产端**：只有一条资产，2026-01-31 的手工估值 1,000,000 CNY，
      持有比例 1（默认），本位币 CNY → 不用换汇 → 合计 1,000,000。
    * **负债端**：只有一条房贷，主表余额 400,000 CNY，没有快照。
      引擎在 ``valuation_input`` 里走
      ``liability.outstanding_principal > 0`` 那一支（按主表余额入账，
      ``source="master"``），持有比例 1 → 合计 400,000。
    * **净资产** = 1,000,000 − 400,000 = **600,000 CNY**。

    除此之外什么都不放 —— 没有流水、没有现金资产、没有外币，
    这样这个数只有一个算法能算出来。
    """
    household = ledger.create_household(name="测试家庭", base_currency="CNY")
    account = ledger.create_account(
        household_id=household.id, name="测试账户",
        account_type="bank", currency="CNY")
    asset = ledger.create_asset(
        household_id=household.id, name="测试资产",
        asset_type="real_estate", currency="CNY", account_id=account.id)
    ledger.record_valuation(Valuation(
        id="val-fixture-1",
        asset_id=asset.id,
        valuation_date=AS_OF,
        amount=Decimal("1000000"),
        currency="CNY",
        method="MANUAL",
    ))
    ledger.record_liability(Liability(
        id="liab-fixture-1",
        household_id=household.id,
        name="测试房贷",
        liability_type="mortgage",
        currency="CNY",
        original_principal=Decimal("400000"),
        outstanding_principal=Decimal("400000"),
    ))
    return {
        "household_id": household.id,
        "account_id": account.id,
        "asset_id": asset.id,
        "liability_id": "liab-fixture-1",
    }


class RouterTestCase(unittest.TestCase):
    """直接调 ``ApiRouter`` 的用例（``:memory:`` 库，同一个线程）。"""

    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.db.migrate()
        self.ctx = api_v1.Context(database=self.db, token=TOKEN, data_dir="")
        self.router = api_v1.ApiRouter(self.ctx)

    def tearDown(self) -> None:
        self.db.close()

    def call(self, method: str, path: str, query=None, body=None,
             token: str = TOKEN, raw: str = None,
             content_type: str = None):
        headers = {}
        if token is not None:
            headers[api_v1.TOKEN_HEADER] = token
        payload = b""
        if raw is not None:
            payload = raw.encode("utf-8")
            headers["Content-Type"] = content_type or "text/csv"
        elif body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = content_type or "application/json"
        return self.router.dispatch(method, path, query or {}, headers, payload)

    @staticmethod
    def body_of(response) -> dict:
        return json.loads(response.body_bytes().decode("utf-8"))


class HttpTestCase(unittest.TestCase):
    """跑真 HTTP 服务的用例（临时目录里的文件库）。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = os.path.join(self.tmp.name, "vlab.db")
        self.data_dir = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data_dir)

        # 老属性备份 —— 这个进程里别的测试也在跑，别把人家踩了。
        self._saved = (DashboardHandler.data_dir, DashboardHandler.web_dir,
                       DashboardHandler.cache_path, DashboardHandler.db_path,
                       DashboardHandler.local_token, DashboardHandler.api_context)
        DashboardHandler.data_dir = self.data_dir
        DashboardHandler.web_dir = os.path.join(REPO_ROOT, "src", "vlab", "web")
        DashboardHandler.cache_path = ""       # 没报告 → 老路由 /api/report 应回 503
        DashboardHandler.db_path = self.db_path
        DashboardHandler.local_token = TOKEN
        DashboardHandler.api_context = None    # 惰性重建，别复用别的库的上下文

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)
        self.addCleanup(self._restore)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _restore(self) -> None:
        (DashboardHandler.data_dir, DashboardHandler.web_dir,
         DashboardHandler.cache_path, DashboardHandler.db_path,
         DashboardHandler.local_token, DashboardHandler.api_context) = self._saved

    # -- HTTP 小工具 ------------------------------------------------------
    def request(self, method: str, path: str, body=None, headers=None,
                raw: str = None, content_type: str = None):
        """发一个请求，返回 ``(状态码, 响应体字节, 响应头)``。"""
        # 路径里可能有中文（"不存在的家庭"）—— HTTP 请求行是 ASCII，
        # 得先百分号编码，服务端 ``parse_qs`` 会把它解回来。
        url = "http://127.0.0.1:%d%s" % (self.port, quote(path, safe="/?=&:+"))
        head = dict(headers or {})
        data = None
        if raw is not None:
            data = raw.encode("utf-8")
            head.setdefault("Content-Type", content_type or "text/csv")
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            head.setdefault("Content-Type", content_type or "application/json")
        req = urllib.request.Request(url, data=data, headers=head, method=method)
        opener = urllib.request.build_opener()
        try:
            with opener.open(req, timeout=15) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    def get_json(self, path: str, headers=None):
        status, raw, head = self.request("GET", path, headers=headers)
        return status, json.loads(raw.decode("utf-8")), head

    def post_json(self, path: str, body=None, token: str = TOKEN,
                  headers=None, raw: str = None, content_type: str = None):
        head = dict(headers or {})
        if token is not None:
            head[api_v1.TOKEN_HEADER] = token
        status, raw_body, head = self.request("POST", path, body=body,
                                               headers=head, raw=raw,
                                               content_type=content_type)
        try:
            return status, json.loads(raw_body.decode("utf-8")), head
        except (UnicodeDecodeError, json.JSONDecodeError):
            return status, raw_body, head

    # -- 账本夹具 ---------------------------------------------------------
    def seed(self) -> dict:
        """在**测试线程**里把账搭好（文件库 → 服务线程也看得见）。"""
        db = Database(self.db_path)
        try:
            db.migrate()
            ledger = LedgerService(db)
            return build_fixture(ledger)
        finally:
            db.close()


# ===========================================================================
# 一、成功路径
# ===========================================================================

class ApiV1SuccessTest(HttpTestCase):

    def test_health_reports_the_version_and_the_time(self):
        status, body, _ = self.get_json("/api/v1/health")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertIn("version", body)
        self.assertIn("server_time", body)

    def test_session_hands_out_the_local_token(self):
        status, body, _ = self.get_json("/api/v1/session")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["token"], TOKEN)
        self.assertTrue(body["write_protected"])

    def test_households_can_be_created_and_listed(self):
        status, body, _ = self.post_json("/api/v1/households",
                                          {"name": "新家庭", "base_currency": "CNY"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["household"]["name"], "新家庭")
        self.assertEqual(body["household"]["base_currency"], "CNY")
        self.assertIn("id", body["household"])
        self.assertIn("created_at", body["household"])

        status, body, _ = self.get_json("/api/v1/households")
        self.assertEqual(status, 200)
        names = [h["name"] for h in body["households"]]
        self.assertIn("新家庭", names)

    def test_accounts_can_be_created_and_listed(self):
        fixture = self.seed()
        status, body, _ = self.post_json("/api/v1/accounts", {
            "household_id": fixture["household_id"],
            "name": "新账户", "type": "brokerage", "currency": "CNY",
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["account"]["type"], "brokerage")
        self.assertEqual(body["account"]["currency"], "CNY")
        self.assertEqual(body["account"]["owner_ratio"], "1")

        status, body, _ = self.get_json(
            "/api/v1/accounts?household_id=%s" % fixture["household_id"])
        self.assertEqual(status, 200)
        self.assertTrue(any(a["name"] == "新账户" for a in body["accounts"]))

    def test_assets_can_be_created_and_listed(self):
        fixture = self.seed()
        status, body, _ = self.post_json("/api/v1/assets", {
            "household_id": fixture["household_id"],
            "name": "新资产", "asset_type": "fund", "currency": "CNY",
            "account_id": fixture["account_id"], "ownership_ratio": "0.5",
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["asset"]["name"], "新资产")
        self.assertEqual(body["asset"]["ownership_ratio"], "0.5")
        self.assertEqual(body["asset"]["status"], "ACTIVE")
        self.assertIsNone(body["asset"]["valuation"])

        status, body, _ = self.get_json(
            "/api/v1/assets?household_id=%s" % fixture["household_id"])
        self.assertEqual(status, 200)
        assets = {a["name"]: a for a in body["assets"]}
        self.assertIn("测试资产", assets)
        self.assertIsNotNone(assets["测试资产"]["valuation"])
        self.assertEqual(assets["测试资产"]["valuation"]["amount"], "1000000")

    def test_valuations_can_be_created_and_listed(self):
        fixture = self.seed()
        status, body, _ = self.post_json(
            "/api/v1/assets/%s/valuations" % fixture["asset_id"],
            {"valuation_date": "2026-02-28", "amount": "1100000",
             "method": "MANUAL"})
        self.assertEqual(status, 200)
        self.assertEqual(body["valuation"]["amount"], "1100000")
        self.assertEqual(body["valuation"]["valuation_date"], "2026-02-28")
        self.assertIn("id", body["valuation"])
        self.assertIn("quality_status", body["valuation"])

        status, body, _ = self.get_json(
            "/api/v1/assets/%s/valuations" % fixture["asset_id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(body["valuations"]), 2)
        self.assertEqual(body["valuations"][-1]["amount"], "1100000")

    def test_liabilities_can_be_created_and_listed(self):
        fixture = self.seed()
        status, body, _ = self.post_json("/api/v1/liabilities", {
            "household_id": fixture["household_id"],
            "name": "新负债", "currency": "CNY",
            "outstanding_principal": "120000", "original_principal": "200000",
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["liability"]["outstanding_principal"], "120000")
        self.assertEqual(body["liability"]["original_principal"], "200000")
        self.assertEqual(body["liability"]["status"], "ACTIVE")
        self.assertIsNone(body["liability"]["latest_snapshot"])

        status, body, _ = self.get_json(
            "/api/v1/liabilities?household_id=%s" % fixture["household_id"])
        self.assertEqual(status, 200)
        names = [x["name"] for x in body["liabilities"]]
        self.assertIn("测试房贷", names)
        self.assertIn("新负债", names)

    def test_wealth_overview_reports_the_ledger(self):
        fixture = self.seed()
        status, body, _ = self.get_json(
            "/api/v1/wealth/overview?household_id=%s&as_of=2026-01-31"
            % fixture["household_id"])
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["as_of"], "2026-01-31")
        self.assertEqual(body["base_currency"], "CNY")
        self.assertEqual(body["total_assets"], EXPECTED_TOTAL_ASSETS)
        self.assertEqual(body["total_liabilities"], EXPECTED_TOTAL_LIABILITIES)
        self.assertEqual(body["net_worth"], EXPECTED_NET_WORTH)
        self.assertEqual(body["unvalued"], [])
        self.assertTrue(body["data_revision"].startswith("rev:"))
        self.assertIn("cash_reconciliation", body)

    def test_wealth_balance_sheet_has_the_full_payload(self):
        fixture = self.seed()
        status, body, _ = self.get_json(
            "/api/v1/wealth/balance-sheet?household_id=%s&as_of=2026-01-31"
            % fixture["household_id"])
        self.assertEqual(status, 200)
        for key in ("as_of", "as_of_date", "base_currency", "total_assets",
                    "total_liabilities", "net_worth", "assets", "liabilities",
                    "unvalued", "linked_liabilities"):
            self.assertIn(key, body)
        self.assertEqual(body["net_worth"], EXPECTED_NET_WORTH)
        self.assertEqual(len(body["assets"]), 1)
        self.assertEqual(len(body["liabilities"]), 1)

    def test_snapshots_can_be_created_and_read_back(self):
        fixture = self.seed()
        status, body, _ = self.post_json("/api/v1/wealth/snapshots", {
            "household_id": fixture["household_id"], "as_of": "2026-01-31"})
        self.assertEqual(status, 200)
        self.assertEqual(body["snapshot"]["net_worth"], EXPECTED_NET_WORTH)
        self.assertEqual(body["snapshot"]["as_of"], "2026-01-31")

        for path in ("/api/v1/wealth/history?household_id=%s"
                     % fixture["household_id"],
                     "/api/v1/wealth/snapshots?household_id=%s"
                     % fixture["household_id"]):
            status, body, _ = self.get_json(path)
            self.assertEqual(status, 200)
            self.assertEqual(len(body["snapshots"]), 1)
            snapshot = body["snapshots"][0]
            self.assertEqual(snapshot["net_worth"], EXPECTED_NET_WORTH)
            self.assertIn("data_revision", snapshot)
            self.assertIn("calculation_version", snapshot)
            self.assertIn("created_at", snapshot)

    def test_import_preview_then_commit(self):
        fixture = self.seed()
        csv_text = "name,type,currency\n导入资产,property,CNY\n"
        status, body, _ = self.post_json(
            "/api/v1/imports/preview?household_id=%s&import_type=asset"
            % fixture["household_id"], raw=csv_text, token=TOKEN)
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertIn("batch_id", body)
        self.assertIn("detected_mapping", body)
        self.assertIn("headers", body)
        self.assertIn("summary", body)
        self.assertIn("rows", body)
        self.assertIn("errors", body)
        self.assertEqual(body["summary"]["total_rows"], 1)

        status, body, _ = self.post_json("/api/v1/imports/commit", {
            "batch_id": body["batch_id"],
            "household_id": fixture["household_id"],
        })
        self.assertEqual(status, 200)
        self.assertEqual(body["imported"], 1)
        self.assertEqual(body["failed"], 0)

        status, body, _ = self.get_json(
            "/api/v1/assets?household_id=%s" % fixture["household_id"])
        self.assertEqual(status, 200)
        self.assertTrue(any(a["name"] == "导入资产" for a in body["assets"]))

    def test_an_import_batch_can_be_read_back(self):
        fixture = self.seed()
        status, body, _ = self.post_json(
            "/api/v1/imports/preview?household_id=%s"
            % fixture["household_id"],
            body={"file_name": "a.csv", "import_type": "asset",
                  "rows": [{"name": "读回来的资产", "type": "property",
                            "currency": "CNY"}]})
        self.assertEqual(status, 200)
        batch_id = body["batch_id"]

        status, body, _ = self.get_json("/api/v1/imports/%s" % batch_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["batch"]["id"], batch_id)
        self.assertEqual(len(body["rows"]), 1)
        self.assertIn("errors", body)

    def test_market_data_status_reads_the_local_cache(self):
        cache = os.path.join(self.data_dir, "sh510300.json")
        with open(cache, "w", encoding="utf-8") as handle:
            json.dump([{"d": "2026-01-30", "c": 4.2}], handle)
        status, body, _ = self.get_json("/api/v1/market-data/status")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["rows"]), 1)
        row = body["rows"][0]
        self.assertEqual(row["code"], "sh510300")
        self.assertEqual(row["name"], "沪深300ETF")
        self.assertEqual(row["last_date"], "2026-01-30")
        self.assertEqual(row["rows"], 1)

    def test_market_data_refresh_starts_in_the_background(self):
        fetched = []
        original = api_v1._fetch_quote

        def fake_fetch(code, data_dir):
            fetched.append(code)
            return {"code": code, "rows": 0, "written": False, "reason": "测试"}

        api_v1._fetch_quote = fake_fetch
        self.addCleanup(setattr, api_v1, "_fetch_quote", original)

        status, body, _ = self.post_json("/api/v1/market-data/refresh",
                                          {"codes": ["sh510300"]})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(body["started"])
        self.assertEqual(body["codes"], ["sh510300"])

        for _ in range(100):
            if fetched:
                break
            threading.Event().wait(0.05)
        self.assertEqual(fetched, ["sh510300"])

    def test_backup_export_is_an_attachment(self):
        fixture = self.seed()
        status, raw, head = self.request(
            "GET", "/api/v1/backup/export?household_id=%s"
            % fixture["household_id"],
            headers={api_v1.TOKEN_HEADER: TOKEN})
        self.assertEqual(status, 200)
        self.assertIn("attachment", head.get("Content-Disposition", ""))
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(len(payload["households"]), 1)
        self.assertEqual(len(payload["assets"]), 1)
        self.assertEqual(len(payload["valuations"]), 1)

    def test_backup_export_needs_the_local_token(self):
        """导出 = 把整个账本倒出来 —— 跟写操作一样敏感，所以要令牌。

        Phase 7 之前这个端点是 GET 裸奔的：局域网里 anybody 一个
        ``curl http://<你的机器>:8765/api/v1/backup/export`` 就能拿走
        全部财务历史。
        """
        fixture = self.seed()
        status, raw, head = self.request(
            "GET", "/api/v1/backup/export?household_id=%s"
            % fixture["household_id"])
        self.assertEqual(status, 401)
        body = json.loads(raw.decode("utf-8"))
        self.assertEqual(body["error"]["code"], "unauthorized")

    def test_backup_export_does_not_leak_the_absolute_path(self):
        """导出文件是要往外发的，里面不该夹带这台机器的目录结构。"""
        fixture = self.seed()
        status, raw, _ = self.request(
            "GET", "/api/v1/backup/export?household_id=%s"
            % fixture["household_id"],
            headers={api_v1.TOKEN_HEADER: TOKEN})
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertNotIn(os.sep, payload["database"])
        self.assertEqual(payload["database"], "vlab.db")


# ===========================================================================
# 二、错误路径
# ===========================================================================

class ApiV1ErrorTest(HttpTestCase):

    def test_a_missing_parameter_is_an_invalid_request(self):
        status, body, _ = self.get_json("/api/v1/accounts")
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "invalid_request")
        self.assertIn("message", body["error"])

    def test_an_illegal_parameter_is_an_invalid_request(self):
        fixture = self.seed()
        status, body, _ = self.get_json(
            "/api/v1/wealth/overview?household_id=%s&as_of=不是日期"
            % fixture["household_id"])
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "invalid_request")

        status, body, _ = self.post_json("/api/v1/assets", {
            "household_id": fixture["household_id"], "name": "坏份额",
            "asset_type": "fund", "ownership_ratio": "3"})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "invalid_request")

    def test_a_missing_field_is_an_invalid_request(self):
        fixture = self.seed()
        status, body, _ = self.post_json("/api/v1/assets",
                                          {"household_id": fixture["household_id"]})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], "invalid_request")

    def test_an_unknown_id_is_not_found(self):
        status, body, _ = self.get_json(
            "/api/v1/accounts?household_id=不存在的家庭")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "not_found")

        status, body, _ = self.get_json("/api/v1/assets/不存在的资产/valuations")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "not_found")

        status, body, _ = self.get_json("/api/v1/imports/不存在的批次")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "not_found")

    def test_an_unknown_endpoint_is_not_found(self):
        status, body, _ = self.get_json("/api/v1/没有这个端点")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"]["code"], "not_found")


# ===========================================================================
# 三、令牌
# ===========================================================================

class ApiV1TokenTest(HttpTestCase):

    def test_a_write_without_a_token_is_unauthorized(self):
        status, body, _ = self.post_json("/api/v1/households",
                                          {"name": "没令牌"}, token=None)
        self.assertEqual(status, 401)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"]["code"], "unauthorized")

    def test_a_write_with_a_wrong_token_is_unauthorized(self):
        status, body, _ = self.post_json("/api/v1/households",
                                          {"name": "错令牌"}, token="wrong-token")
        self.assertEqual(status, 401)
        self.assertEqual(body["error"]["code"], "unauthorized")

    def test_a_write_with_the_right_token_succeeds(self):
        status, body, _ = self.post_json("/api/v1/households",
                                          {"name": "对令牌"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])

    def test_a_read_does_not_need_a_token(self):
        status, _, _ = self.get_json("/api/v1/households")
        self.assertEqual(status, 200)


# ===========================================================================
# 四、老路由没坏
# ===========================================================================

class LegacyRoutesTest(HttpTestCase):

    def test_healthz_still_answers(self):
        status, raw, _ = self.request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw.decode("utf-8"))["ok"])

    def test_api_report_still_reports_503_when_there_is_no_report(self):
        status, raw, _ = self.request("GET", "/api/report")
        self.assertEqual(status, 503)
        body = json.loads(raw.decode("utf-8"))
        self.assertIn("error", body)
        self.assertIn("report not built", body["error"])

    def test_api_sandbox_still_rejects_a_bad_body(self):
        status, raw, _ = self.request("POST", "/api/sandbox",
                                       raw="{不是 json",
                                       content_type="application/json")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw.decode("utf-8"))["error"],
                         "invalid JSON body")

    def test_api_sandbox_still_rejects_bad_weights(self):
        # 老路由的判定是 ``weights = body.get("weights") or {}`` 之后再查类型，
        # 所以只有**非空**的非字典才会被拒 —— 这里照旧的行为断言。
        status, raw, _ = self.request("POST", "/api/sandbox",
                                       body={"weights": "不是对象"})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw.decode("utf-8"))["error"],
                         "weights must be an object")

    def test_the_old_routes_do_not_need_a_token(self):
        """老路由**不加**令牌 —— ``/api/sandbox`` 是只算不写的。

        ``scripts/backend_check.js`` 与 ``browser_check.js`` 直接调它，
        加了令牌就等于把现有 E2E 打断。真要写账的都在 ``/api/v1`` 那边，
        那边的 POST 一律要令牌。
        """
        status, raw, _ = self.request("POST", "/api/sandbox",
                                       body={"weights": {}})
        self.assertNotEqual(status, 401)

    def test_the_server_serves_the_react_bundle(self):
        """后端模式必须把 React 包发出去 —— 否则打开就是白页。

        壳页 ``index.html`` 引用的是 ``<script src="app.js">`` 与
        ``<link href="app.css">``。这两个文件 2026-12-01 之前不存在
        （那时前端是单个 index.html），所以这条曾经没有对应的东西可测。
        迁到 React 之后，少一条路由就等于后端模式整页白屏 ——
        而单测、全绿，静态站 E2E 也全绿（静态站用的是另一套路径）。
        """
        for path, marker in (("/app.js", b"createRoot"),
                             ("/app.css", b".kpis")):
            status, raw, head = self.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertGreater(len(raw), 1000, path)
            self.assertIn(marker, raw, path)
            self.assertIn("utf-8", head.get("Content-Type", ""), path)

    def test_the_shell_page_references_the_bundle(self):
        """壳页必须引用 app.js / app.css —— 引用错了路由也白搭。"""
        status, raw, _ = self.request("GET", "/")
        self.assertEqual(status, 200)
        html = raw.decode("utf-8")
        self.assertIn('src="app.js"', html)
        self.assertIn('href="app.css"', html)
        self.assertIn('id="app"', html)


# ===========================================================================
# 五、安全修复
# ===========================================================================

class SecurityFixTest(HttpTestCase):

    def test_the_default_host_is_localhost_only(self):
        """Phase 6 修复一：默认只监听本机。

        这条断言钉住的是**决定**本身 —— 哪天有人把默认值改回
        ``0.0.0.0``，测试必须先红。
        """
        self.assertEqual(DEFAULT_HOST, "127.0.0.1")

    def test_the_response_never_has_a_wildcard_cors_header(self):
        """Phase 6 修复三：CORS 不再是 ``*``。"""
        for path in ("/healthz", "/api/v1/health", "/api/v1/households"):
            _, _, head = self.request("GET", path)
            self.assertNotEqual(head.get("Access-Control-Allow-Origin"), "*")
            self.assertIsNone(head.get("Access-Control-Allow-Origin"))

    def test_a_cross_origin_request_gets_no_cors_header(self):
        """跨源：浏览器自会拦，我们连头都不回。"""
        _, _, head = self.request(
            "GET", "/api/v1/session",
            headers={"Origin": "http://evil.example.com"})
        self.assertIsNone(head.get("Access-Control-Allow-Origin"))

    def test_a_same_origin_request_gets_its_origin_back(self):
        origin = "http://127.0.0.1:%d" % self.port
        _, _, head = self.request("GET", "/api/v1/session",
                                  headers={"Origin": origin})
        self.assertEqual(head.get("Access-Control-Allow-Origin"), origin)

    def test_the_token_is_not_leaked_to_a_cross_origin_page(self):
        """跨源页面拿不到令牌 —— 因为响应根本过不了浏览器的关。"""
        status, raw, head = self.request(
            "GET", "/api/v1/session",
            headers={"Origin": "http://evil.example.com"})
        self.assertEqual(status, 200)          # 服务端照常回答
        self.assertIsNone(head.get("Access-Control-Allow-Origin"))
        # 响应体里确实有令牌 —— 拦在浏览器那一侧，不在服务这一侧。
        self.assertIn("token", json.loads(raw.decode("utf-8")))


# ===========================================================================
# 六、数字对得上（接口层不重算）
# ===========================================================================

class WealthConsistencyTest(HttpTestCase):

    def test_the_api_agrees_with_the_wealth_service(self):
        fixture = self.seed()
        db = Database(self.db_path)
        try:
            service = WealthService(db)
            expected = service.payload(fixture["household_id"], AS_OF)
        finally:
            db.close()

        status, body, _ = self.get_json(
            "/api/v1/wealth/overview?household_id=%s&as_of=2026-01-31"
            % fixture["household_id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["total_assets"], expected["total_assets"])
        self.assertEqual(body["total_liabilities"], expected["total_liabilities"])
        self.assertEqual(body["net_worth"], expected["net_worth"])
        # 只有**最终净额**可以写死：资产 100 万 − 负债 40 万 = 60 万。
        self.assertEqual(body["net_worth"], EXPECTED_NET_WORTH)
        self.assertEqual(body["total_assets"], EXPECTED_TOTAL_ASSETS)
        self.assertEqual(body["total_liabilities"], EXPECTED_TOTAL_LIABILITIES)

    def test_the_balance_sheet_endpoint_matches_the_service(self):
        fixture = self.seed()
        db = Database(self.db_path)
        try:
            service = WealthService(db)
            expected = service.payload(fixture["household_id"], AS_OF)
        finally:
            db.close()

        status, body, _ = self.get_json(
            "/api/v1/wealth/balance-sheet?household_id=%s&as_of=2026-01-31"
            % fixture["household_id"])
        self.assertEqual(status, 200)
        self.assertEqual(body["total_assets"], expected["total_assets"])
        self.assertEqual(body["total_liabilities"], expected["total_liabilities"])
        self.assertEqual(body["net_worth"], expected["net_worth"])
        self.assertEqual(len(body["assets"]), len(expected["assets"]))
        self.assertEqual(len(body["liabilities"]), len(expected["liabilities"]))


# ===========================================================================
# 七、内存库直调（不需要 HTTP 的那些）
# ===========================================================================

class ApiRouterDirectTest(RouterTestCase):

    def test_a_write_without_a_token_is_unauthorized(self):
        response = self.call("POST", "/api/v1/households",
                             body={"name": "没令牌"}, token=None)
        self.assertEqual(response.status, 401)
        body = self.body_of(response)
        self.assertEqual(body["error"]["code"], "unauthorized")

    def test_the_router_returns_the_expected_shape(self):
        response = self.call("GET", "/api/v1/health")
        self.assertEqual(response.status, 200)
        body = self.body_of(response)
        self.assertIs(body["ok"], True)
        self.assertIn("version", body)

    def test_a_database_that_cannot_be_opened_does_not_take_the_server_down(self):
        """库开不出来 → 500 internal_error，老路由照常可用。"""
        ctx = api_v1.Context(db_path="/这个目录不存在/账本.db", token=TOKEN)
        router = api_v1.ApiRouter(ctx)
        response = router.dispatch("GET", "/api/v1/households", {}, {}, b"")
        self.assertEqual(response.status, 500)
        body = json.loads(response.body_bytes().decode("utf-8"))
        self.assertEqual(body["error"]["code"], "internal_error")

    def test_money_is_always_a_string(self):
        """金额一律字符串 —— Decimal 不能直接 JSON 化，字符串也保精度。"""
        ledger = LedgerService(self.db)
        build_fixture(ledger)
        response = self.call(
            "GET", "/api/v1/wealth/overview",
            query={"household_id": [ledger.households.list_all()[0].id],
                   "as_of": ["2026-01-31"]})
        body = self.body_of(response)
        self.assertIsInstance(body["net_worth"], str)
        self.assertIsInstance(body["total_assets"], str)
        self.assertIsInstance(body["total_liabilities"], str)

    def test_a_liability_can_be_created_with_a_share(self):
        """联名负债：只算我这一部分（Phase 7 之前这里是被 400 打回的）。"""
        ledger = LedgerService(self.db)
        fixture = build_fixture(ledger)
        response = self.call("POST", "/api/v1/liabilities", body={
            "household_id": fixture["household_id"], "name": "半份负债",
            "currency": "CNY", "outstanding_principal": "100",
            "ownership_ratio": "0.5"})
        self.assertEqual(response.status, 200)
        body = self.body_of(response)
        self.assertEqual(body["liability"]["ownership_ratio"], "0.5")

    def test_a_liability_share_outside_the_range_is_rejected(self):
        ledger = LedgerService(self.db)
        fixture = build_fixture(ledger)
        response = self.call("POST", "/api/v1/liabilities", body={
            "household_id": fixture["household_id"], "name": "超额负债",
            "currency": "CNY", "outstanding_principal": "100",
            "ownership_ratio": "1.5"})
        self.assertEqual(response.status, 400)
        body = self.body_of(response)
        self.assertEqual(body["error"]["code"], "invalid_request")

    def test_a_liability_share_must_be_positive(self):
        """份额为 0 在域层被拒 —— 不能靠"按 0 入账"糊弄过去。"""
        ledger = LedgerService(self.db)
        fixture = build_fixture(ledger)
        response = self.call("POST", "/api/v1/liabilities", body={
            "household_id": fixture["household_id"], "name": "零份负债",
            "currency": "CNY", "outstanding_principal": "100",
            "ownership_ratio": "0"})
        self.assertEqual(response.status, 422)
        body = self.body_of(response)
        self.assertEqual(body["error"]["code"], "invalid_request")


if __name__ == "__main__":
    unittest.main()
