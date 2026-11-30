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
"""
from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_PORT = 8765
DEFAULT_HOST = "0.0.0.0"


class DashboardHandler(BaseHTTPRequestHandler):
    data_dir = DATA_DIR = ""
    web_dir = WEB_DIR = ""
    cache_path = ""
    server_version = "vlab/1.1"

    def log_message(self, fmt, *args):  # 静音默认日志
        pass

    # -- helpers ----------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str, cache: bool = False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=300" if cache else "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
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
            self._json({"error": "not found", "path": path}, 404)
            return
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype)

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
        if path in ("/", "/index.html"):
            self._file(os.path.join(self.web_dir, "index.html"),
                       "text/html; charset=utf-8")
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
        if path == "/api/sandbox":
            self._sandbox()
            return
        self.do_GET()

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
          host: str = DEFAULT_HOST, cache_path: str = "") -> None:
    """启动面板服务（阻塞）。"""
    DashboardHandler.data_dir = data_dir
    DashboardHandler.web_dir = web_dir
    DashboardHandler.cache_path = cache_path
    srv = ThreadingHTTPServer((host, port), DashboardHandler)
    print(f"vlab dashboard serving on http://{host}:{port}")
    print(f"  data : {data_dir}")
    print(f"  web  : {web_dir}")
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
    a = ap.parse_args()
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    serve(port=a.port,
          data_dir=os.path.join(here, "data"),
          web_dir=os.path.join(here, "src", "vlab", "web"),
          cache_path=os.path.join(here, "results", "report.json"))
