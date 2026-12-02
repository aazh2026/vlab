# -*- coding: utf-8 -*-
"""Phase 7 安全测试：把「查过的洞」钉成回归。

这个文件不发明新的安全模型 —— 它把 Phase 7 测绘（``p7-security``）
逐条查过的攻击面写成**会红的断言**。没被钉住的东西迟早会退化：
今天的「结构上就安全」在改代码时会悄悄变成「碰巧安全」。

五组
----
==========  ==========================================================
组          钉住什么
==========  ==========================================================
A 路径穿越  请求路径 / 导入文件名 / 行情代码都出不了指定目录
B 注入      CSV 公式、SQL 注入、CSV 导出（全仓不该有）
C HTML      前端不拼 HTML、不 eval
D 绑定权限  默认只听本机、账本文件 0600、令牌不落盘
E 写守卫    有写副作用的端点都要令牌
==========  ==========================================================

为什么要有 B 组里的「全仓没有 CSV 导出」这种断言
------------------------------------------------
CSV 注入（``=cmd|...``）只有在**有人用 Excel 打开导出文件**时才会中招。
现在没有 CSV 导出 —— 那就没有这个攻击面。与其写一句注释说
「以后别加 CSV 导出」，不如写一条断言：真要加的话，
这条测试会红，强迫作者同时想清楚注入这件事。
"""
import json
import os
import re
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from urllib.parse import quote

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from vlab.infrastructure.database.connection import (  # noqa: E402
    Database,
    harden_file_permissions,
)
from vlab.web import api_v1  # noqa: E402
from vlab.web.server import DEFAULT_HOST, DashboardHandler  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_ROOT = os.path.join(REPO_ROOT, "src")

#: 测试用的本地写操作令牌。
TOKEN = "test-local-token"

#: 一行会触发 Excel 公式的输入。
#:
#: 这不是"病毒" —— 它只是一个**字符串**。危险在于下游有人拿表格软件
#: 打开它，并且表格软件会执行以 ``=`` 开头的单元格。
FORMULA_CELL = "=cmd|'/c calc'!A1"

#: 一句经典的 SQL 注入。
SQL_INJECTION = "'; DROP TABLE households;--"


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# ===========================================================================
# A 组：路径穿越
# ===========================================================================

class PathTraversalTest(unittest.TestCase):
    """请求里的路径片段不该能指挥服务去读它不该读的文件。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data_dir)
        self.db_path = os.path.join(self.tmp.name, "vlab.db")
        self.report_path = os.path.join(self.tmp.name, "report.json")

        self._saved = (DashboardHandler.data_dir, DashboardHandler.web_dir,
                       DashboardHandler.cache_path, DashboardHandler.db_path,
                       DashboardHandler.local_token, DashboardHandler.api_context)
        DashboardHandler.data_dir = self.data_dir
        DashboardHandler.web_dir = os.path.join(SRC_ROOT, "vlab", "web")
        DashboardHandler.cache_path = self.report_path
        DashboardHandler.db_path = self.db_path
        DashboardHandler.local_token = TOKEN
        DashboardHandler.api_context = None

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

    def _request(self, method: str, path: str, headers=None, body=None):
        url = "http://127.0.0.1:%d%s" % (self.port, quote(path, safe="/?=&:+"))
        data = None
        head = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            head.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, headers=head, method=method)
        opener = urllib.request.build_opener()
        try:
            with opener.open(req, timeout=15) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    # -- A1 ------------------------------------------------------------
    def test_a_traversing_path_is_not_served(self):
        """``/../../etc/passwd`` 之类要么 404，要么根本不是那个文件。"""
        for path in ("/../../etc/passwd",
                     "/..%2f..%2fetc%2fpasswd",
                     "/%2e%2e/%2e%2e/etc/passwd",
                     "/app.js/../../../../etc/passwd"):
            status, raw, _ = self._request("GET", path)
            self.assertIn(status, (400, 404), "路径 %s 不该被服务" % path)
            self.assertNotIn(b"root:", raw)

    def test_a_404_does_not_echo_the_request_path(self):
        """404 里带路径等于告诉别人服务装在哪、文件叫什么。

        Phase 7 之前 ``_file()`` 会回 ``{"error":"not found","path":<绝对路径>}``
        —— 那是本机目录结构外泄。
        """
        status, raw, _ = self._request("GET", "/does-not-exist.js")
        self.assertEqual(status, 404)
        body = raw.decode("utf-8")
        self.assertNotIn(self.tmp.name, body)
        self.assertNotIn(os.sep, body)

    # -- A2 ------------------------------------------------------------
    def test_the_favicon_is_empty(self):
        """``/favicon.ico`` 直接 204 —— 不该去磁盘上找同名文件。"""
        status, raw, _ = self._request("GET", "/favicon.ico")
        self.assertEqual(status, 204)
        self.assertEqual(raw, b"")

    # -- A3 ------------------------------------------------------------
    def test_a_market_code_cannot_point_outside_the_data_dir(self):
        """行情代码会变成落盘的文件名 —— 带 ``/`` 的代码必须被拒。"""
        db = Database(self.db_path)
        try:
            db.migrate()
        finally:
            db.close()
        for code in ("../../evil", "/tmp/pwn", "a/b/c", "..", "sh510300/../x"):
            status, raw, _ = self._request(
                "POST", "/api/v1/market-data/refresh",
                headers={api_v1.TOKEN_HEADER: TOKEN},
                body={"codes": [code]})
            self.assertEqual(status, 400, "代码 %r 不该被接受" % code)
            body = json.loads(raw.decode("utf-8"))
            self.assertEqual(body["error"]["code"], "invalid_request")

    def test_a_normal_market_code_is_still_accepted(self):
        """别把门焊死了：正常代码还得能过。"""
        db = Database(self.db_path)
        try:
            db.migrate()
        finally:
            db.close()
        status, raw, _ = self._request(
            "POST", "/api/v1/market-data/refresh",
            headers={api_v1.TOKEN_HEADER: TOKEN},
            body={"codes": ["sh510300", "usSPY.OQ"]})
        self.assertEqual(status, 200)
        body = json.loads(raw.decode("utf-8"))
        self.assertEqual(body["codes"], ["sh510300", "usSPY.OQ"])

    # -- A4 ------------------------------------------------------------
    def test_an_import_file_name_never_becomes_a_path(self):
        """导入的 ``file_name`` 只是元数据 —— 不落盘，也不拼路径。"""
        from vlab.application.ledger import LedgerService

        db = Database(self.db_path)
        try:
            db.migrate()
            household = LedgerService(db).create_household("导入家庭")
        finally:
            db.close()
        marker = os.path.join(self.tmp.name, "pwned.csv")
        status, raw, _ = self._request(
            "POST", "/api/v1/imports/preview",
            headers={api_v1.TOKEN_HEADER: TOKEN},
            body={"household_id": household.id,
                  "file_name": "../../../" + marker,
                  "import_type": "transaction",
                  "rows": [{"date": "2026-01-05", "type": "BUY", "symbol": "sh510300",
                            "quantity": "100", "price": "4.0", "amount": "400",
                            "currency": "CNY"}]})
        self.assertEqual(status, 200)
        body = json.loads(raw.decode("utf-8"))
        # 文件名被**原样记进库**（一列元数据）—— 不是被当成路径用过。
        db = Database(self.db_path)
        try:
            rows = db.connection.execute(
                "SELECT file_name FROM import_batches WHERE id = ?",
                (body["batch_id"],)).fetchall()
        finally:
            db.close()
        self.assertEqual(rows[0]["file_name"], "../../../" + marker)
        # 磁盘上什么都没多出来。
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "..",
                                                     "pwned.csv")))


# ===========================================================================
# B 组：注入
# ===========================================================================

class InjectionTest(unittest.TestCase):
    """数据进得来，但**别的东西**不该跟着进来。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(os.path.join(self.tmp.name, "vlab.db"))
        self.db.migrate()
        self.addCleanup(self.db.close)

    # -- B1 ------------------------------------------------------------
    def test_a_formula_cell_is_stored_as_plain_text(self):
        """``=cmd|...`` 进库就是一段字符串，不该被"清洗"成别的东西。

        也不该被**执行**：库里没有它，导出里也只有它本身。
        """
        from vlab.application.ledger import LedgerService

        ledger = LedgerService(self.db)
        household = ledger.create_household("测试家庭")
        account = ledger.create_account(household.id, "现金", "bank", "CNY")
        asset = ledger.create_asset(household.id, FORMULA_CELL, "cn_equity",
                                    "CNY", account_id=account.id)
        rows = self.db.connection.execute(
            "SELECT name FROM assets WHERE id = ?", (asset.id,)).fetchall()
        self.assertEqual(rows[0]["name"], FORMULA_CELL)

    def test_the_repo_exports_no_csv_at_all(self):
        """全仓没有 CSV 导出 → 没有「Excel 打开就执行公式」的出口。

        真要加 CSV 导出的话，这条测试会红 —— 那是**故意的**：
        提醒作者同时想清楚公式注入怎么办。
        """
        offenders = []
        for base, dirs, files in os.walk(SRC_ROOT):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules")]
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(base, name)
                text = _read(path)
                if re.search(r"csv\.writer|DictWriter|to_csv", text):
                    offenders.append(os.path.relpath(path, REPO_ROOT))
        self.assertEqual(offenders, [],
                         "出现了 CSV 导出：%s —— 先想清楚公式注入" % offenders)

    # -- B2 ------------------------------------------------------------
    def test_sql_injection_through_a_name_does_nothing(self):
        """名字里塞 SQL 不会把表删了 —— 全仓的 SQL 都是参数化的。"""
        from vlab.application.ledger import LedgerService

        ledger = LedgerService(self.db)
        household = ledger.create_household("正常家庭")
        ledger.create_household(SQL_INJECTION)
        conn = self.db.connection
        names = [r["name"] for r in conn.execute(
            "SELECT name FROM households ORDER BY created_at").fetchall()]
        self.assertIn("正常家庭", names)
        self.assertIn(SQL_INJECTION, names)
        tables = [r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertIn("households", tables)

    # -- B3 ------------------------------------------------------------
    def test_the_backup_export_is_json_not_csv(self):
        """导出是 JSON 附件 —— 不是能丢进 Excel 的表格。"""
        from vlab.web import api_v1 as api

        ctx = api.Context(database=self.db, token=TOKEN, data_dir="")
        router = api.ApiRouter(ctx)
        response = router.dispatch(
            "GET", "/api/v1/backup/export", {}, {api.TOKEN_HEADER: TOKEN}, b"")
        self.assertEqual(response.status, 200)
        self.assertIn("application/json", response.content_type)
        body = json.loads(response.body_bytes().decode("utf-8"))
        self.assertIn("households", body)


# ===========================================================================
# C 组：HTML 注入
# ===========================================================================

class HtmlInjectionTest(unittest.TestCase):
    """前端不拼 HTML、不 eval —— 内容只是数据。"""

    def _walk_sources(self):
        for base, dirs, files in os.walk(os.path.join(REPO_ROOT, "webapp", "src")):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules")]
            for name in files:
                if name.endswith((".js", ".jsx")):
                    yield os.path.join(base, name)

    def test_the_react_sources_never_build_html_by_hand(self):
        """``dangerouslySetInnerHTML`` / ``eval`` / ``new Function`` 一律不许有。

        React 默认把文本转义，所以「用户输入」到「界面」这条路上不需要
        手写 HTML。一旦有人写下 ``dangerouslySetInnerHTML``，用户输入
        就可能变成可执行脚本。
        """
        patterns = ("dangerouslySetInnerHTML", "eval(", "new Function(")
        offenders = []
        for path in self._walk_sources():
            text = _read(path)
            for pattern in patterns:
                if pattern in text:
                    offenders.append("%s: %s" % (os.path.relpath(path, REPO_ROOT),
                                                 pattern))
        self.assertEqual(offenders, [])

    def test_the_sandbox_engine_never_touches_the_dom_as_html(self):
        """``sandbox.js`` 是纯计算引擎 —— 它不碰 DOM。"""
        path = os.path.join(SRC_ROOT, "vlab", "web", "sandbox.js")
        text = _read(path)
        for pattern in ("innerHTML", "eval(", "new Function(",
                        "insertAdjacentHTML", "document.write"):
            self.assertNotIn(pattern, text,
                             "sandbox.js 里不该出现 %s" % pattern)

    def test_the_backend_serves_json_not_built_html(self):
        """后端不拼 HTML —— 错误响应也是 JSON。

        查的是**字符串字面量**，不是注释：注释里提一句
        ``<script src="app.js">`` 是说明，代码里拼 ``"<div>..."`` 才是
        拼 HTML。
        """
        import ast

        html_re = re.compile(r"<\s*(div|html|body|script|p|span)\b")
        offenders = []
        for base, dirs, files in os.walk(os.path.join(SRC_ROOT, "vlab", "web")):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(base, name)
                tree = ast.parse(_read(path))
                docstrings = set()
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Module, ast.ClassDef,
                                         ast.FunctionDef, ast.AsyncFunctionDef)):
                        body = getattr(node, "body", None)
                        if body and isinstance(body[0], ast.Expr) and \
                                isinstance(body[0].value, ast.Constant) and \
                                isinstance(body[0].value.value, str):
                            docstrings.add(id(body[0].value))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Constant) and \
                            isinstance(node.value, str) and \
                            id(node) not in docstrings:
                        if html_re.search(node.value):
                            offenders.append(os.path.relpath(path, REPO_ROOT))
                            break
        self.assertEqual(offenders, [])


# ===========================================================================
# D 组：绑定地址与文件权限
# ===========================================================================

class BindingAndPermissionTest(unittest.TestCase):
    """默认只听本机；账本文件只有本人能读。"""

    def test_the_default_host_is_the_loopback_address(self):
        self.assertEqual(DEFAULT_HOST, "127.0.0.1")

    def test_there_is_exactly_one_server_construction_site(self):
        """服务只在一个地方起 —— 免得别处偷偷换个地址监听。"""
        offenders = []
        for base, dirs, files in os.walk(os.path.join(SRC_ROOT, "vlab")):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(base, name)
                text = _read(path)
                if "ThreadingHTTPServer(" in text and "server.py" not in path:
                    offenders.append(os.path.relpath(path, REPO_ROOT))
        self.assertEqual(offenders, [])

    def test_the_ledger_file_is_only_readable_by_its_owner(self):
        """账本里有资产、负债、估值 —— 属私密财务数据。

        SQLite 建文件时用的是进程 umask（默认 0644，同机人人可读），
        所以连接工厂要自己把权限收成 0600。
        """
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "vlab.db")
        conn = Database(path)
        try:
            conn.migrate()
        finally:
            conn.close()
        mode = stat.S_IMODE(os.stat(path).st_mode)
        self.assertEqual(mode, 0o600,
                         "账本文件权限是 %s —— 同机的别的用户能读" % oct(mode))

    def test_an_existing_world_readable_ledger_is_tightened(self):
        """老库是 0644 建的 —— 连上以后要补一刀。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "old.db")
        with open(path, "wb") as f:
            f.write(b"")
        os.chmod(path, 0o644)
        conn = Database(path)
        try:
            conn.migrate()
        finally:
            conn.close()
        mode = stat.S_IMODE(os.stat(path).st_mode)
        self.assertEqual(mode, 0o600)

    def test_the_wal_sidecars_are_tightened_too(self):
        """``-wal`` / ``-shm`` 里同样是账本数据。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "vlab.db")
        conn = Database(path)
        try:
            conn.migrate()
            conn.connection.execute("CREATE TABLE t (x INTEGER)")
        finally:
            conn.close()
        for suffix in ("-wal", "-shm"):
            sidecar = path + suffix
            if not os.path.exists(sidecar):
                continue
            mode = stat.S_IMODE(os.stat(sidecar).st_mode)
            self.assertEqual(mode, 0o600, "%s 的权限是 %s" % (suffix, oct(mode)))

    def test_hardening_never_breaks_an_in_memory_database(self):
        """``:memory:`` 没有文件 —— 收权限的那段代码得绕开。"""
        harden_file_permissions(":memory:")  # 不该抛

    def test_the_token_is_never_written_to_disk(self):
        """令牌只在内存里（环境变量或启动时随机生成）—— 不落盘。"""
        offenders = []
        for base, dirs, files in os.walk(os.path.join(SRC_ROOT, "vlab")):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(base, name)
                text = _read(path)
                if re.search(r"open\([^)]*token[^)]*['\"]w", text):
                    offenders.append(os.path.relpath(path, REPO_ROOT))
        self.assertEqual(offenders, [])


# ===========================================================================
# E 组：写守卫
# ===========================================================================

class WriteGuardTest(unittest.TestCase):
    """有写副作用的端点都要令牌。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data_dir)
        self.db_path = os.path.join(self.tmp.name, "vlab.db")
        self.report_path = os.path.join(self.tmp.name, "report.json")

        self._saved = (DashboardHandler.data_dir, DashboardHandler.web_dir,
                       DashboardHandler.cache_path, DashboardHandler.db_path,
                       DashboardHandler.local_token, DashboardHandler.api_context)
        DashboardHandler.data_dir = self.data_dir
        DashboardHandler.web_dir = os.path.join(SRC_ROOT, "vlab", "web")
        DashboardHandler.cache_path = self.report_path
        DashboardHandler.db_path = self.db_path
        DashboardHandler.local_token = TOKEN
        DashboardHandler.api_context = None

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

    def _request(self, method: str, path: str, headers=None, body=None):
        url = "http://127.0.0.1:%d%s" % (self.port, quote(path, safe="/?=&:+"))
        data = None
        head = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            head.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, headers=head, method=method)
        opener = urllib.request.build_opener()
        try:
            with opener.open(req, timeout=15) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    # -- E1 ------------------------------------------------------------
    def test_rebuild_without_a_token_is_refused(self):
        """``/api/rebuild`` 会抓行情、重写报告 —— GET 裸奔就是漏洞。

        别的网站放一个 ``<img src="http://127.0.0.1:8765/api/rebuild">``
        就能让你的机器重新抓一轮数据。Phase 7 之前就是这样。
        """
        status, raw, _ = self._request("GET", "/api/rebuild")
        self.assertEqual(status, 401)
        self.assertNotEqual(
            raw, b"", "拒绝时不该返回任何内容")
        body = json.loads(raw.decode("utf-8"))
        self.assertEqual(body["error"], "unauthorized")

    def test_rebuild_does_not_write_a_report_without_a_token(self):
        """被拒的请求**不许**留下副作用（报告文件不该被创建）。"""
        self._request("GET", "/api/rebuild")
        self.assertFalse(os.path.exists(self.report_path))

    # -- E2 ------------------------------------------------------------
    def test_the_session_token_is_only_handed_to_the_loopback(self):
        """局域网里的机器拿不到写令牌。

        CORS 只挡浏览器，挡不住 ``curl``。真正把写权限按在这台机器上的
        是这条 —— 请求不是从回环地址来的，就不给令牌。
        """
        ctx = api_v1.Context(token=TOKEN, database=None)
        router = api_v1.ApiRouter(ctx)
        response = router.dispatch("GET", "/api/v1/session", {}, {}, b"",
                                   client_address="192.168.50.103")
        self.assertEqual(response.status, 403)
        body = json.loads(response.body_bytes().decode("utf-8"))
        self.assertEqual(body["error"]["code"], "forbidden")
        self.assertNotIn("token", body)

    def test_the_session_token_is_handed_to_the_loopback(self):
        """本机照常拿得到 —— 不然前端就写不了账了。"""
        ctx = api_v1.Context(token=TOKEN, database=None)
        router = api_v1.ApiRouter(ctx)
        response = router.dispatch("GET", "/api/v1/session", {}, {}, b"",
                                   client_address="127.0.0.1")
        self.assertEqual(response.status, 200)
        body = json.loads(response.body_bytes().decode("utf-8"))
        self.assertEqual(body["token"], TOKEN)

    def test_the_loopback_check_covers_ipv6_and_localhost(self):
        for address in ("127.0.0.1", "127.5.6.7", "::1", "localhost", ""):
            ctx = api_v1.Context(token=TOKEN, database=None)
            router = api_v1.ApiRouter(ctx)
            response = router.dispatch("GET", "/api/v1/session", {}, {}, b"",
                                       client_address=address)
            self.assertEqual(response.status, 200, "地址 %r 该算本机" % address)

    # -- E3 ------------------------------------------------------------
    def test_the_bulk_export_needs_the_token(self):
        """导出备份 = 把整个账本倒出来 —— 跟写操作一样敏感。"""
        ctx = api_v1.Context(token=TOKEN, database=None)
        router = api_v1.ApiRouter(ctx)
        response = router.dispatch("GET", "/api/v1/backup/export", {}, {}, b"")
        self.assertEqual(response.status, 401)

    def test_ordinary_reads_stay_open(self):
        """别把门焊死：普通读接口仍然开放（面板要能直接打开）。"""
        ctx = api_v1.Context(token=TOKEN, database=None)
        router = api_v1.ApiRouter(ctx)
        response = router.dispatch("GET", "/api/v1/health", {}, {}, b"")
        self.assertEqual(response.status, 200)


if __name__ == "__main__":
    unittest.main()
