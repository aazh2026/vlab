# -*- coding: utf-8 -*-
"""本地面板服务 / Local dashboard server.

只用 Python 标准库（``http.server``），零第三方依赖。

路由
----
``/``                    面板页面（HTML）
``/api/report``          回测报告 JSON
``/api/rebuild``         重新抓取数据并生成报告（POST/GET 均可）
``/api/sandbox``         自定义策略沙盒：POST 权重配置，回测 + 样本内/外
``/api/universe``        各标的在指定窗口内的可投资状态
``/healthz``             健康检查
``/api/v1/*``            账本接口层（新命名空间，见 ``vlab/web/api_v1.py``）

三条安全约定（Phase 6）
----------------------
1. **默认只监听本机**（``127.0.0.1``）。要放开必须显式 ``--host 0.0.0.0``，
   启动横幅会提醒。
2. **写操作要本地令牌**：POST 必须带 ``X-VLAB-Token``，令牌来自环境变量
   ``VLAB_LOCAL_TOKEN``，没设就在启动时随机生成并打印。
3. **CORS 只允许同源**：请求的 ``Origin`` 与 ``Host`` 同源才回
   ``Access-Control-Allow-Origin``，跨源一律不回（浏览器自会拦）。

Phase 7 补的两条
---------------
4. **有写副作用的老路由也要令牌**：``/api/rebuild`` 会抓行情、重写报告，
   以前 GET 就能触发（跨站 GET 即可）。现在必须带 ``X-VLAB-Token``。
5. **令牌只发给回环地址**：``GET /api/v1/session`` 只在请求来自
   ``127.0.0.1`` / ``::1`` 时才回写令牌 —— 局域网里的其它机器拿不到它，
   也就写不了账本（要跨机写就显式设 ``VLAB_LOCAL_TOKEN``）。
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

DEFAULT_PORT = 8765

#: 默认只监听本机 —— 放开到整个局域网必须显式传 ``--host``。
DEFAULT_HOST = "127.0.0.1"

#: 账本库（``/api/v1`` 用；老路由一次都不碰它）。
DEFAULT_DB = "vlab.db"


def _resolve_token() -> str:
    """本地写操作令牌。

    优先用环境变量 ``VLAB_LOCAL_TOKEN``（方便脚本与自动化）；
    没设就现生成一个随机串 —— 服务每次启动都不一样，
    这样"把服务开到 ``0.0.0.0``"不会顺带变成"把写权限开到 ``0.0.0.0``"。
    """
    token = (os.environ.get("VLAB_LOCAL_TOKEN") or "").strip()
    return token or secrets.token_urlsafe(24)


def _api_module():
    """拿到 ``vlab.web.api_v1`` 模块。

    直接 ``python3 src/vlab/web/server.py`` 跑的时候，包不在 ``sys.path`` 上，
    所以自己把 ``src`` 补进去（跟 ``_universe`` 里干的是同一件事）。
    """
    import sys
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    if root not in sys.path:
        sys.path.insert(0, root)
    from vlab.web import api_v1
    return api_v1



class DashboardHandler(BaseHTTPRequestHandler):
    data_dir = DATA_DIR = ""
    web_dir = WEB_DIR = ""
    cache_path = ""
    server_version = "vlab/1.1"

    #: 账本库路径（``/api/v1`` 惰性打开）。
    db_path = DEFAULT_DB

    #: 本地写操作令牌（``serve()`` 启动时生成或从环境变量取）。
    local_token = ""

    #: ``/api/v1`` 的应用层上下文（惰性创建，数据库也是惰性打开的）。
    api_context = None

    def log_message(self, fmt, *args):  # 静音默认日志
        pass

    # -- helpers ----------------------------------------------------------
    def _same_origin(self, origin: str) -> bool:
        """请求的 ``Origin`` 与 ``Host`` 是不是同一个源。

        只放**同源**：面板自己发的请求带 ``Origin``（``Host`` 一样）；
        别的站点发来的要么不带、要么带着别的域名 —— 那种一律不放行。
        """
        if not origin or origin == "null":
            return False
        try:
            netloc = urlsplit(origin).netloc.lower()
        except ValueError:
            return False
        host = (self.headers.get("Host") or "").lower()
        return bool(netloc) and netloc == host

    def _send(self, code: int, body: bytes, ctype: str, cache: bool = False,
              headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=300" if cache else "no-store")
        # CORS 只允许同源：以前这里是 `*`，等于对全网敞开。
        # 现在只有 Origin 与 Host 同源才回这个头；跨源**不回**，
        # 浏览器自己会拦（这正是"跨源页面读不到写操作令牌"的原因）。
        origin = self.headers.get("Origin")
        if origin and self._same_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, code: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _file(self, path: str, ctype: str):
        if not os.path.exists(path):
            # 不回显绝对路径 —— 404 里带路径等于告诉别人服务装在哪。
            self._json({"error": "not found"}, 404)
            return
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype)

    def _token_ok(self) -> bool:
        """请求带对的本地令牌吗（``X-VLAB-Token``）。

        用于**有写副作用**的老路由（``/api/rebuild``：抓行情 + 写盘）。
        比对用 ``compare_digest`` —— 免得令牌能被逐字符试出来。
        """
        token = self.local_token or ""
        given = self.headers.get("X-VLAB-Token") or ""
        return bool(token) and secrets.compare_digest(given, token)

    def _market_candidates(self):
        """market.js 的候选路径（按优先级）。

        market.js 是构建产物（由 ``scripts/build_site.py`` 从本地行情
        缓存生成），体积大且可复现，因此不入库。静态站的那一份由
        build_site.py 直接写进 ``site/`` 与 ``docs/``。

        注意：``server.py`` 位于 ``<repo>/src/vlab/web/``，
        所以到仓库根需要 **4** 层 dirname（web → vlab → src → repo）。
        """
        here = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))))
        return [
            os.path.join(self.web_dir, "market.js"),
            os.path.join(here, "site", "market.js"),
            os.path.join(here, "docs", "market.js"),
        ]

    # -- routes -----------------------------------------------------------
    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/v1"):
            self._api_v1("GET", path)
            return
        if path in ("/", "/index.html"):
            self._file(os.path.join(self.web_dir, "index.html"),
                       "text/html; charset=utf-8")
        elif path == "/app.js":
            # React 应用包（构建产物，与 index.html 一起入库）。
            # 少了它，后端模式打开就是一张白页 ——
            # 壳页引的是 <script src="app.js">。
            self._file(os.path.join(self.web_dir, "app.js"),
                       "application/javascript; charset=utf-8")
        elif path == "/app.css":
            self._file(os.path.join(self.web_dir, "app.css"),
                       "text/css; charset=utf-8")
        elif path == "/sandbox.js":
            # 纯前端回测引擎（浏览器端）。后端模式下虽然用不到，
            # 但必须能取到 —— 否则 <script src="sandbox.js"> 会 404，
            # 页面在控制台报错，且无法优雅降级到纯前端模式。
            self._file(os.path.join(self.web_dir, "sandbox.js"),
                       "application/javascript; charset=utf-8")
        elif path == "/market.js":
            # 行情矩阵 —— 纯前端沙盒的数据源。
            # 它是**生成物**（体积大、可复现），不入库：
            #   优先取构建产物 site/market.js，
            #   其次取仓库根的 market.js（便于手工放置）。
            for cand in self._market_candidates():
                if os.path.exists(cand):
                    self._file(cand, "application/javascript; charset=utf-8")
                    return
            self._json({"error": "not found",
                        "note": "run `python3 scripts/build_site.py` to "
                                "generate market.js"}, 404)
        elif path == "/api/report":
            if self.cache_path and os.path.exists(self.cache_path):
                with open(self.cache_path, "rb") as f:
                    self._send(200, f.read(), "application/json; charset=utf-8")
            else:
                self._json({"error": "report not built; run `python3 -m vlab report`"}, 503)
        elif path == "/api/rebuild":
            # 这一条**有写副作用**（抓行情 + 重写 report.json），
            # 所以必须带本地令牌。以前 GET 就能触发 ——
            # 别的网站放个 <img src=".../api/rebuild"> 就能让你的机器重建报告。
            if not self._token_ok():
                self._json({"error": "unauthorized",
                            "note": "写操作需要 X-VLAB-Token 头"}, 401)
                return
            self._rebuild()
        elif path == "/api/universe":
            self._universe()
        elif path == "/api/sandbox":
            self._sandbox()
        elif path == "/healthz":
            self._json({"ok": True, "ts": time.time()})
        elif path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/v1"):
            self._api_v1("POST", path)
            return
        if path == "/api/sandbox":
            self._sandbox()
            return
        self.do_GET()

    # -- /api/v1 ----------------------------------------------------------
    @classmethod
    def _api_context(cls):
        """``/api/v1`` 的应用层上下文（惰性创建）。

        数据库也是**惰性**打开的 —— 第一次真的用到 ``/api/v1`` 才开，
        而且开了打不开也不会连累老路由（老路由压根不碰它）。
        """
        if cls.api_context is None:
            api_v1 = _api_module()
            cls.api_context = api_v1.Context(
                db_path=cls.db_path,
                data_dir=cls.data_dir,
                token_provider=lambda: cls.local_token,
            )
        return cls.api_context

    def _read_body(self) -> bytes:
        """读请求体（``/api/v1`` 用；老路由的 ``_read_json_body`` 不变）。"""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return b""
        return self.rfile.read(n)

    def _api_v1(self, method: str, path: str):
        """把 ``/api/v1/*`` 交给接口层处理。"""
        api_v1 = _api_module()
        ctx = self._api_context()
        query = api_v1.parse_query(self.path.split("?", 1)[1]
                                   if "?" in self.path else "")
        body = self._read_body()
        try:
            response = api_v1.ApiRouter(ctx).dispatch(
                method, path, query, self.headers, body,
                client_address=self.client_address[0])
        except Exception as exc:  # 兜底：接口层自己不该把异常抛出来
            self._json({"ok": False, "error": {
                "code": api_v1.ERROR_INTERNAL,
                "message": f"{type(exc).__name__}: {exc}"}}, 500)
            return
        self._send(response.status, response.body_bytes(),
                   response.content_type, headers=response.headers)

    # -- sandbox ----------------------------------------------------------
    def _read_json_body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return obj if isinstance(obj, dict) else None

    def _sandbox(self):
        """自定义策略沙盒：跑一次回测 + 样本内/样本外切分。

        用户在面板上配置资产权重，这里负责跑。权重不足 1 的部分留在
        现金；不可投资的标的权重不转嫁 —— 这两条都由引擎保证。
        """
        body = self._read_json_body()
        if body is None:
            self._json({"error": "invalid JSON body"}, 400)
            return
        weights = body.get("weights") or {}
        if not isinstance(weights, dict):
            self._json({"error": "weights must be an object"}, 400)
            return
        try:
            from vlab import sandbox
            res = sandbox.analyze_weights(
                weights,
                data_dir=self.data_dir,
                window=body.get("window") or "A",
                rebal=body.get("rebal") or "monthly",
                cash0=float(body.get("cash0") or 1_000_000.0),
                split_ratio=float(body.get("split_ratio") or 0.7),
                # 闲置现金年化利率 —— 默认 0（保守），由用户显式选择
                cash_apy=float(body.get("cash_apy") or 0.0),
            )
        except Exception as exc:
            self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)
            return
        self._json(res)

    def _universe(self):
        """各标的在指定窗口内的可投资状态。"""
        import sys
        sys.path.insert(0, os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))))
        from vlab import sandbox
        try:
            win = "A"
            if "?" in self.path:
                from urllib.parse import parse_qs
                q = parse_qs(self.path.split("?", 1)[1])
                win = (q.get("window") or ["A"])[0]
            rows = sandbox.universe_availability(self.data_dir, win)
        except Exception as exc:
            self._json({"error": str(exc)}, 500)
            return
        self._json({"window": win, "universe": rows})

    # -- rebuild ----------------------------------------------------------
    def _rebuild(self):
        """重新抓取数据并生成报告（耗时较长，异步执行）。"""
        import sys
        sys.path.insert(0, os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))))
        from vlab.datasource import fetch
        from vlab.engine import UNIVERSE, load_series
        from vlab.report import build_report, save

        def work():
            try:
                codes = [c for c, *_ in UNIVERSE] + [
                    "ixsh000300", "ixsh000922", "ixsh000015", "ixsh000905"]
                for c in dict.fromkeys(codes):
                    fetch(c, self.data_dir)
                fx_status = {}
                series = load_series(data_dir=self.data_dir, fx_status=fx_status)
                pit_series = load_series(data_dir=self.data_dir,
                                         semantics="point_in_time")
                rep = build_report(series, fx_status=fx_status,
                                   pit_series=pit_series)
                save(rep, self.cache_path)
            except Exception as e:  # pragma: no cover
                print("rebuild failed:", e)

        t = threading.Thread(target=work, daemon=True)
        t.start()
        self._json({"status": "rebuilding", "note": "数据抓取与回测在后台进行，稍后刷新页面"})


def serve(port: int = DEFAULT_PORT, data_dir: str = "", web_dir: str = "",
          host: str = DEFAULT_HOST, cache_path: str = "",
          db_path: str = DEFAULT_DB) -> None:
    """启动面板服务（阻塞）。

    ``host`` 默认 ``127.0.0.1`` —— 只有本机能访问。要放开到整个局域网
    必须显式传 ``--host 0.0.0.0``，横幅会明确提示这一点。
    """
    DashboardHandler.data_dir = data_dir
    DashboardHandler.web_dir = web_dir
    DashboardHandler.cache_path = cache_path
    DashboardHandler.db_path = db_path
    # 写操作令牌：环境变量优先，否则现生成一个随机的。
    DashboardHandler.local_token = _resolve_token()
    srv = ThreadingHTTPServer((host, port), DashboardHandler)
    print(f"vlab dashboard serving on http://{host}:{port}")
    print(f"  data : {data_dir}")
    print(f"  web  : {web_dir}")
    print(f"  db   : {db_path}")
    print(f"  写操作令牌（X-VLAB-Token）: {DashboardHandler.local_token}")
    if host in ("127.0.0.1", "localhost", "::1"):
        print("  只有本机能访问；要放开用 --host 0.0.0.0")
    else:
        print(f"  ⚠ 监听在 {host} —— 同网段的人能访问；"
              "写操作仍需要上面的令牌")
    print("  Ctrl+C to stop")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        srv.server_close()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--db", default=DEFAULT_DB,
                    help="账本库路径（/api/v1 用；老路由不碰它）")
    a = ap.parse_args()
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    serve(port=a.port,
          host=a.host,
          db_path=a.db,
          data_dir=os.path.join(here, "data"),
          web_dir=os.path.join(here, "src", "vlab", "web"),
          cache_path=os.path.join(here, "results", "report.json"))
