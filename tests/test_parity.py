# -*- coding: utf-8 -*-
"""前后端一致性测试 / Frontend-backend parity tests.

背景
----
纯前端沙盒（``src/vlab/web/sandbox.js``）与 Python 引擎
（``src/vlab/engine.py``）是**两份独立实现**。两份实现算出不同的数字，
是这个项目最不能接受的失败 —— 它的立意是"诚实的回测"，
如果静态站和后端给出两个年化，那诚实性就没了。

因此这里把 node 对拍（``scripts/parity_check.js``）纳入 CI：
只要 JS 与 Python 的任何一个指标不一致，测试就失败。

另外还锁住几件事：

* ``market.js`` 的**格式**与 ``build_site.py`` 的产出严格一致
  （同一份 fixture，避免"站点导出的数据"与"对拍校验的数据"分叉）。
* 站点构建产物里**必须**包含 ``market.js`` 与 ``sandbox.js``，
  否则 GitHub Pages 上的沙盒会静默变成死的 —— 这正是本项目
  之前踩过的坑（静态站 ``fetch("api/sandbox")`` 必然 404）。

**如何运行**::

    python3 -m unittest discover -s tests -v
"""
import json
import re
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
SCRIPTS = os.path.join(ROOT, "scripts")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "parity.json")
SANDBOX_JS = os.path.join(SRC, "vlab", "web", "sandbox.js")
#: React 化之后前端源码在 webapp/src/，壳页是 webapp/src/index.html
WEBAPP_SRC = os.path.join(ROOT, "webapp", "src")
SHELL_HTML = os.path.join(WEBAPP_SRC, "index.html")
#: 构建产物（入库）：src/vlab/web/app.js
BUNDLE_JS = os.path.join(SRC, "vlab", "web", "app.js")
DOCS = os.path.join(ROOT, "docs")

sys.path.insert(0, SRC)
sys.path.insert(0, SCRIPTS)


def _node() -> str:
    return shutil.which("node") or ""


def _frontend_source() -> str:
    """把 ``webapp/src/**`` 拼成一份文本。

    老前端是一个 HTML 文件，行为约束都对着它写。React 化之后源码散在
    几十个文件里，但**要守的行为没变**（面板真的读那些字段、真的有
    离线兜底、真的有 id 钩子）。所以这里把源码拼起来再断言 ——
    守的是行为，不是文件布局。
    """
    parts = []
    for dirpath, dirnames, filenames in os.walk(WEBAPP_SRC):
        dirnames.sort()
        for name in sorted(filenames):
            p = os.path.join(dirpath, name)
            try:
                with open(p, encoding="utf-8") as f:
                    parts.append(f.read())
            except (OSError, UnicodeDecodeError):
                continue
    return "\n".join(parts)


class TestParityFixture(unittest.TestCase):
    """fixture 与构建产物的一致性。"""

    def test_fixture_exists(self):
        """fixture 必须存在 —— 它由 scripts/parity_fixture.py 生成。

        仓库里**不**提交 fixture（体积大、可复现），
        但 CI 会在跑测试前生成它。
        """
        if not os.path.exists(FIXTURE):
            self.skipTest("fixture 未生成（CI 会先跑 parity_fixture.py）")
        self.assertTrue(os.path.getsize(FIXTURE) > 0)

    def test_market_payload_matches_site_export(self):
        """build_site.py 的行情打包函数必须与 fixture 用的是同一个。

        这是"站点导出的数据"与"对拍校验的数据"不会分叉的前提。
        """
        from build_site import _market_payload
        from vlab.engine import load_series

        series = load_series(data_dir=os.path.join(ROOT, "data"))
        if not series:
            self.skipTest("无本地行情数据")
        payload = _market_payload(series)
        self.assertIn("dates", payload)
        self.assertIn("assets", payload)
        # 稀疏编码：下标必须严格递增
        for code, a in payload["assets"].items():
            idx = a["i"]
            self.assertEqual(len(idx), len(a["p"]), f"{code}: 下标与价格长度不一致")
            self.assertEqual(idx, sorted(idx), f"{code}: 下标未排序")
            self.assertTrue(all(0 <= i < len(payload["dates"]) for i in idx),
                            f"{code}: 下标越界")

    def test_market_js_uses_same_sparse_encoding(self):
        """前端 alignSparse 的前提：下标是全局日期轴的下标。"""
        if not os.path.exists(FIXTURE):
            self.skipTest("fixture 未生成")
        with open(FIXTURE, encoding="utf-8") as f:
            fx = json.load(f)
        n = len(fx["market"]["dates"])
        for code, a in fx["market"]["assets"].items():
            self.assertTrue(all(0 <= i < n for i in a["i"]),
                            f"{code}: fixture 下标越界")


class TestParityCasesCoverTheInterestingPaths(unittest.TestCase):
    """用例必须真的踩到那些"算错了也不一定看得出来"的分支。

    闲置现金计息就是典型：默认配置里权重刚好加总到 1，初始现金是 0，
    利息只剩调仓日零头那几百块 —— 两份实现就算复利口径不一样，
    差个几毛钱也照样"通过"。所以这里要求：**必须**有一个用例是
    真金白银地闲置一大笔（权重加总 < 1）并且在计息。
    """

    maxDiff = 2000

    @classmethod
    def setUpClass(cls):
        import parity_fixture
        cls.CASES = parity_fixture.CASES

    def test_a_case_really_leaves_idle_cash_earning_interest(self):
        hits = []
        for (name, _win, _rebal, weights, cash_apy, _split) in self.CASES:
            if cash_apy and sum(weights.values()) < 1.0:
                hits.append((name, sum(weights.values()), cash_apy))
        self.assertTrue(hits,
                        msg="没有一个用例是「权重加总 < 1 且现金计息」—— "
                            "利息路径没被重量级地验证过")
        # 闲置比例要够大，差一口钱也不会被察觉
        name, invested, apy = max(hits, key=lambda h: 1.0 - h[1])
        self.assertLessEqual(invested, 0.7,
                             msg=f"用例「{name}」闲置比例太小（投了 {invested}）")
        self.assertGreater(apy, 0.0)

    def test_every_case_declares_a_sane_cash_rate(self):
        for (name, _win, _rebal, _w, cash_apy, _split) in self.CASES:
            self.assertIsInstance(cash_apy, float, msg=name)
            self.assertGreaterEqual(cash_apy, 0.0, msg=name)
            self.assertLessEqual(cash_apy, 0.2, msg=name)

    def test_the_idle_cash_case_really_earns_interest(self):
        """跑一次 fixture，确认那笔利息不是 0。"""
        if not os.path.exists(FIXTURE):
            self.skipTest("fixture 未生成")
        with open(FIXTURE, encoding="utf-8") as f:
            fx = json.load(f)
        earners = [(c["name"], (c.get("expected") or {}).get("interest_earned") or 0.0)
                   for c in fx["cases"] if c.get("cash_apy")]
        self.assertTrue(earners, msg="fixture 里没有计息用例")
        big = [(n, v) for n, v in earners if v > 10_000]
        self.assertTrue(big,
                        msg=f"计息用例的利息都太小：{earners} —— "
                            f"复利口径错一点也发现不了")


class TestStaticSiteHasFrontendSandbox(unittest.TestCase):
    """静态站必须带上前端沙盒的两件套 —— 这是本项目踩过的坑。"""

    def test_index_references_market_and_sandbox(self):
        with open(SHELL_HTML, encoding="utf-8") as f:
            html = f.read()
        self.assertIn('src="market.js"', html,
                      "面板必须引用 market.js（纯前端沙盒的数据源）")
        self.assertIn('src="sandbox.js"', html,
                      "面板必须引用 sandbox.js（纯前端回测引擎）")
        self.assertIn('src="app.js"', html,
                      "壳页必须引用应用 bundle")
        self.assertIn('id="app"', html,
                      "壳页必须留着 React 挂载点")

    def test_sandbox_js_exists_and_is_not_empty(self):
        self.assertTrue(os.path.exists(SANDBOX_JS), "缺少 sandbox.js")
        with open(SANDBOX_JS, encoding="utf-8") as f:
            js = f.read()
        self.assertGreater(len(js), 5000, "sandbox.js  suspiciously small")
        self.assertIn("VLAB_SANDBOX", js)
        self.assertIn("normalizeWeights", js)
        self.assertIn("analyzeWeights", js)

    def test_sandbox_js_has_no_python_only_quirks(self):
        """JS 里不能出现 Python 的空值语义（None/True/False）。"""
        with open(SANDBOX_JS, encoding="utf-8") as f:
            js = f.read()
        for bad in ("None", "True", "False", "elif ", "def "):
            self.assertNotIn(bad, js, f"sandbox.js 里出现了 Python 语法：{bad}")

    def test_frontend_falls_back_when_backend_missing(self):
        """面板必须在后端不可用时自动降级到纯前端，而不是报错。"""
        src = _frontend_source()
        self.assertIn("probeBackend", src,
                      "面板必须探测后端是否可用")
        self.assertIn("backendAlive", src,
                      "面板必须记住后端探测结果，避免每次都重试")
        self.assertIn("analyzeWeights", src,
                      "面板必须调用纯前端引擎")


class TestOfflineFallback(unittest.TestCase):
    """双击 docs/index.html（file://）必须能打开 —— 否则"可离线运行"是假的。

    这是一个真实缺陷的回归测试：README、og:description、twitter:description
    都承诺了"单文件可离线运行"，但 fetch("report.json") 在 file:// 下
    被同源策略拦掉，页面只显示"无法加载报告"。
    """

    def setUp(self):
        self.src = _frontend_source()

    def test_has_lazy_offline_loader(self):
        self.assertIn("loadOfflineReport", self.src,
                      "缺少惰性离线加载器")
        # 必须是惰性：900 KB 的 data.js 不该让每个正常访客都下载
        self.assertIn('s.src = "data.js"', self.src,
                      "兜底必须按需加载 data.js")

    def test_reads_injected_report(self):
        self.assertIn("window.VLAB_REPORT", self.src,
                      "兜底必须读取 data.js 注入的 window.VLAB_REPORT")
        self.assertIn("offline: true", self.src,
                      "命中兜底时要留下可观测标记（测试与排查都靠它）")

    def test_fetch_failure_is_tolerated(self):
        """fetch 失败不能被当成致命错误直接抛出。"""
        self.assertIn("fetchErr", self.src,
                      "必须捕获 fetch 失败并在兜底失败后才报错")

    def test_state_is_exposed_for_e2e(self):
        """``window.VLAB_STATE`` 是 E2E 与浏览器排障的接口 —— 不能丢。"""
        self.assertIn("window.VLAB_STATE", self.src,
                      "前端必须把状态挂到 window.VLAB_STATE（E2E 靠它读）")
        for key in ("sb", "offline"):
            self.assertIn(key, self.src,
                          f"状态里必须保留 {key}（E2E 靠它读）")

    def test_built_site_actually_has_data_js(self):
        """构建产物里必须真的有 data.js —— 兜底才不会是空转。"""
        djs = os.path.join(DOCS, "data.js")
        if not os.path.exists(djs):
            self.skipTest("docs/data.js 未构建")
        with open(djs, encoding="utf-8") as f:
            head = f.read(200)
        self.assertIn("window.VLAB_REPORT", head)


class TestEnglishCoverage(unittest.TestCase):
    """EN 模式不该露中文：报告与前端都要有英文名。

    为什么单独立一组：面板有个 EN 按钮，按下去如果只剩半页中文，
    对英文读者来说是"这项目没做完"，比没有这个按钮更糟。
    """

    CJK = re.compile(r"[\u4e00-\u9fff]")

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(DOCS, "report.json"), encoding="utf-8") as f:
            cls.rep = json.load(f)

    def test_every_strategy_has_english_label(self):
        for wk, W in self.rep["windows"].items():
            for key, s in W["strategies"].items():
                en = s.get("label_en") or ""
                self.assertTrue(en, msg=f"{wk}/{key} 缺 label_en")
                self.assertFalse(self.CJK.search(en),
                                 msg=f"{wk}/{key} 的英文名里还有中文：{en}")
                self.assertNotEqual(en, s["label"],
                                    msg=f"{wk}/{key} 的 label_en 只是回退成中文")

    def test_windows_and_allocation_have_english(self):
        for wk, W in self.rep["windows"].items():
            self.assertFalse(self.CJK.search(W.get("label_en", "")),
                             msg=f"窗口 {wk} 缺英文名")
            self.assertFalse(self.CJK.search(W.get("note_en", "")),
                             msg=f"窗口 {wk} 缺英文说明")
        for a in self.rep["allocation"]:
            for k in ("name_en", "layer_en"):
                self.assertFalse(self.CJK.search(a.get(k, "")),
                                 msg=f"配置表 {a['code']} 缺 {k}")
        for u in self.rep["universe"]:
            self.assertFalse(self.CJK.search(u.get("name_en", "")),
                             msg=f"标的 {u['code']} 缺 name_en")

    def test_sandbox_js_has_english_names_for_every_asset(self):
        with open(os.path.join(DOCS, "sandbox.js"), encoding="utf-8") as f:
            js = f.read()
        for u in self.rep["universe"]:
            self.assertIn('"%s":' % u["code"], js,
                          msg=f"sandbox.js 的 NAME_EN 缺 {u['code']}")

    def test_the_universe_table_has_english_twins(self):
        """面板新加的「数据来源与覆盖」一节直接读这张表。

        表里的备注是中文散文，而 EN 模式不许露汉字 —— 所以每条备注
        都配了一份英文孪生。这里钉住：孪生存在、条数对得上、英文里没有汉字。
        """
        rows = self.rep.get("universe_table") or []
        self.assertTrue(rows, msg="报告里没有 universe_table")
        for r in rows:
            notes = r.get("notes") or []
            notes_en = r.get("notes_en") or []
            self.assertEqual(len(notes), len(notes_en),
                             msg=f"{r['code']} 的中英文备注条数对不上")
            self.assertEqual(r.get("note_en"), "; ".join(notes_en))
            for key in ("name_en", "class_en", "note_en"):
                self.assertFalse(self.CJK.search(r.get(key) or ""),
                                 msg=f"{r['code']} 的 {key} 里还有中文")

    def test_the_missing_assets_speak_english(self):
        """缓存缺口的说明也要有英文孪生（EN 模式下同样要显示）。"""
        for m in self.rep.get("missing_assets") or []:
            self.assertTrue(m.get("reason_en"), msg=f"{m['code']} 缺 reason_en")
            self.assertFalse(self.CJK.search(m["reason_en"]),
                             msg=f"{m['code']} 的英文理由里还有中文")

    def test_the_panel_actually_shows_the_provenance(self):
        """面板**必须**真的去读那三个字段。

        面板以前只给结论、不给数据来源：陌生人打开站点看到一屏年化/回撤，
        却看不到这些结论站在什么样的数据上。这一节就是补这个洞的 ——
        要是它只是躺在源码里没人调用，等于没补。
        """
        src = _frontend_source()
        self.assertIn("universe_table", src,
                      msg="面板没有读 universe_table")
        self.assertIn("missing_assets", src,
                      msg="面板没有读 missing_assets")
        self.assertIn("DataPanel", src,
                      msg="面板里没有 DataPanel")
        self.assertIn('id="data"', src,
                      msg="溯源面板没有 id='data'（浏览器检查靠它定位）")

    def test_the_panel_actually_shows_the_property_assumptions(self):
        """房产面板也必须真的去读假设清单。

        同样的道理：假设清单躺在 report.json 里没人渲染，等于没补。
        """
        src = _frontend_source()
        self.assertIn("assumption_rows", src,
                      msg="面板没有读 assumption_rows")
        self.assertIn('id="prop"', src,
                      msg="房产面板没有 id='prop'（浏览器检查靠它定位）")
        self.assertIn("model_rows", src,
                      msg="面板没有读 model_rows（投影区间/涨幅假设会不显示）")
        self.assertIn("scenario_note_en", src,
                      msg="面板没有读英文情景说明（EN 模式下会露中文）")

    def test_the_property_assumptions_are_all_on_the_table(self):
        """报告里的假设行必须覆盖 property.assumptions 的每一个键。"""
        prop = self.rep.get("property") or {}
        base = prop.get("base") or {}
        rows = base.get("assumption_rows") or []
        self.assertTrue(rows, msg="报告里没有 property.base.assumption_rows")
        shown = {r.get("key") for r in rows}
        shown |= {r.get("value_en_key") for r in rows if r.get("value_en_key")}
        hidden = sorted(set(base.get("assumptions") or {}) - shown)
        self.assertEqual(hidden, [], msg=f"这些假设没出现在面板清单里：{hidden}")
        for r in rows:
            self.assertFalse(self.CJK.search(r.get("label_en") or ""),
                             msg=f"{r.get('key')} 的英文标签里还有中文")
            if not r.get("applied"):
                self.assertTrue(r.get("why_zh") and r.get("why_en"),
                                msg=f"{r.get('key')} 标成未计入却没说明原因")


class TestTheSelfCheckIsOnThePage(unittest.TestCase):
    """自证数据必须真的在页面上，而不是只在报告 JSON 里。

    背景：README 把「参数网格搜索（含 overfit gap 与先知基线）」写成
    卖点，可面板从来没读过 ``momentum_demo`` —— 站点读者一个数字都看不到。
    同样的问题还有成本假设（佣金/滑点）、现金计息对照、汇率换算对照。

    这一组测试守三件事：
      1. 面板真的去读这些字段（源码里有）；
      2. 报告真的带着这些字段（中英成对，英文不能夹中文）；
      3. 页面上的结论句和底层数字对得上（现算，不是手抄）。
    """

    CJK = re.compile(r"[\u4e00-\u9fff]")

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(DOCS, "report.json"), encoding="utf-8") as f:
            cls.rep = json.load(f)
        cls.html = _frontend_source()

    def test_the_panel_reads_the_self_check_data(self):
        for key in ("momentum_demo", "cash_check", "fx_check", "fee_bps",
                    "slip_bps"):
            self.assertIn(key, self.html,
                          msg=f"面板没有读 {key}（自证数据还在 JSON 里没人看）")
        self.assertIn('id="selfcheck"', self.html,
                      msg="自证面板没有 id='selfcheck'（浏览器检查靠它定位）")

    def test_the_grid_rows_carry_their_roles(self):
        demo = self.rep.get("momentum_demo") or {}
        rows = demo.get("rows") or []
        self.assertTrue(rows, msg="报告里没有 momentum_demo.rows")
        selected = [r for r in rows if "selected" in (r.get("roles") or [])]
        oracle = [r for r in rows if "oracle" in (r.get("roles") or [])]
        self.assertEqual(len(selected), 1,
                         msg="必须恰好有一行是样本内选中的")
        self.assertEqual(len(oracle), 1, msg="必须恰好有一行是先知基线")
        self.assertEqual(selected[0]["params"], demo.get("selected"))
        self.assertEqual(oracle[0]["params"], demo.get("oracle_params"))

    def test_the_summary_numbers_match_the_rows(self):
        """结论句里的数字必须和表格里的数字一致 —— 现算，不是手抄。"""
        demo = self.rep.get("momentum_demo") or {}
        gap = demo.get("overfit_gap")
        sel = demo.get("selected_oos_metric")
        orc = demo.get("oracle_oos_metric")
        self.assertIsNotNone(gap, msg="报告里没有 overfit_gap")
        self.assertAlmostEqual(gap, orc - sel, places=9,
                               msg="overfit gap 必须等于 oracle − selected")
        for lang in ("zh", "en"):
            s = demo.get(f"summary_{lang}") or ""
            self.assertTrue(s, msg=f"缺 summary_{lang}")
            self.assertIn(f"{gap:.3f}", s,
                          msg=f"summary_{lang} 里没有 overfit gap 的真值 {gap:.3f}")
            self.assertIn(f"{sel:.3f}", s,
                          msg=f"summary_{lang} 里没有 selected OOS 的真值")
            self.assertIn(f"{orc:.3f}", s,
                          msg=f"summary_{lang} 里没有 oracle OOS 的真值")
        self.assertFalse(self.CJK.search(demo.get("summary_en") or ""),
                         msg="summary_en 里混进了中文")
        self.assertFalse(self.CJK.search(demo.get("holdout_en") or ""),
                         msg="holdout_en 里混进了中文")

    def test_the_cross_checks_speak_english(self):
        for section in ("cash_check", "fx_check"):
            chk = self.rep.get(section) or {}
            self.assertTrue(chk.get("note_zh"), msg=f"{section} 缺 note_zh")
            en = chk.get("note_en") or ""
            self.assertTrue(en, msg=f"{section} 缺 note_en")
            self.assertFalse(self.CJK.search(en),
                             msg=f"{section} 的英文说明里混进了中文：{en}")

    def test_the_cost_assumptions_are_in_the_report(self):
        self.assertIsNotNone(self.rep.get("fee_bps"),
                             msg="报告里没有 fee_bps（成本假设没披露）")
        self.assertIsNotNone(self.rep.get("slip_bps"),
                             msg="报告里没有 slip_bps（成本假设没披露）")


class TestThePanelIsValidJavaScript(unittest.TestCase):
    """前端脚本必须能通过语法检查。

    以前面板是一整个 HTML 里的内联脚本，一个漏掉的 ``+`` 就能让整页
    脚本挂掉 —— 而这件事只有浏览器 E2E 能发现（慢、还要起 Chrome）。
    React 化之后源码是 JSX（``node --check`` 解析不了），所以这里检查
    **构建产物**：``src/vlab/web/app.js`` 与 ``sandbox.js``。
    源码本身能不能编过，交给 CI 的 node 构建 job（esbuild 会报错）。
    """

    def _check(self, path: str) -> None:
        node = _node()
        if not node:
            self.skipTest("node 不可用")
        if not os.path.exists(path):
            self.skipTest("%s 未构建" % os.path.relpath(path, ROOT))
        proc = subprocess.run([node, "--check", path],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(
            proc.returncode, 0,
            "%s 有语法错误：\n" % os.path.relpath(path, ROOT)
            + (proc.stdout or "") + (proc.stderr or ""))

    def test_the_bundle_parses(self):
        self._check(BUNDLE_JS)

    def test_the_sandbox_parses(self):
        self._check(SANDBOX_JS)

    def test_the_shell_has_no_inline_script(self):
        """壳页里不该有内联脚本。

        内联脚本既进不了 ``node --check`` 的检查范围，也进不了 bundle
        的指纹覆盖范围 —— 写错一行就是白屏，而且没人查得到。
        """
        with open(SHELL_HTML, encoding="utf-8") as f:
            html = f.read()
        blocks = [
            b for b in re.findall(
                r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S)
            if b.strip()
        ]
        self.assertEqual(blocks, [],
                         msg="壳页里有内联脚本（应全部放进 webapp/src/）")


class TestNodeParity(unittest.TestCase):
    """真正的对拍：JS 引擎 ≡ Python 引擎。"""

    def test_node_parity_check_passes(self):
        node = _node()
        if not node:
            self.skipTest("node 不可用")
        if not os.path.exists(FIXTURE):
            self.skipTest("fixture 未生成（CI 会先跑 parity_fixture.py）")
        proc = subprocess.run(
            [node, os.path.join(SCRIPTS, "parity_check.js")],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(
            proc.returncode, 0,
            "前后端对拍失败：\n" + (proc.stdout or "") + (proc.stderr or ""),
        )
        self.assertIn("对拍通过", proc.stdout)


if __name__ == "__main__":
    unittest.main()
