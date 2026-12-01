#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验已提交的 GitHub Pages 产物是否完整一致 / Verify committed site artifacts.

CI 里不联网重新构建（行情数据是本地缓存，体积大且可复现），
而是校验已提交的 ``docs/`` 产物是否自洽：

* ``index.html`` 存在，且引用的是相对路径的应用产物
* ``app.js`` / ``app.css`` 存在（React 打包产物，Phase 6 起）
* ``report.json`` 能解析，且包含两个回测窗口与免责声明
* 面板需要的 DOM 挂载点都在
* ``DISCLAIMER.txt`` 非空
* **纯前端沙盒的两件套（``market.js`` + ``sandbox.js``）都在**，
  且 ``index.html`` 引用了它们 —— 否则 GitHub Pages 上的沙盒是死的

最后一条是本项目踩过的坑：静态站上的沙盒走 ``fetch("api/sandbox")``，
Pages 没有后端，陌生人点「跑回测」只会看到报错。

报告的读取路径
--------------
Phase 6 起前端是 React（源码 ``webapp/src/``，产物 ``app.js``），
"读 ``api/report`` 还是 ``report.json``" 变成**运行时**决策
（见 ``webapp/src/lib/loadReport.js``）：先试 ``api/report``，不通再试
``report.json``，最后退回 ``data.js``。所以产物里检查的是
``app.js`` 里有没有这些路径，而不是 ``index.html`` 里有没有那句 fetch。

用法::

    python3 scripts/verify_site.py
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "docs")
WEBAPP_SRC = os.path.join(ROOT, "webapp", "src")

REQUIRED_IDS = ["app"]

#: 纯前端沙盒必须随站点发布的两件套
FRONTEND_SANDBOX_FILES = ["market.js", "sandbox.js"]

#: React 应用产物（Phase 6 起）
FRONTEND_APP_FILES = ["app.js", "app.css"]


def fail(msg: str) -> None:
    print("✗ " + msg)
    sys.exit(1)


def _parse_js_name_map(js: str, var_name: str) -> dict:
    """从 sandbox.js 里抽出 ``var NAME_EN = { ... };`` 的键值对。"""
    start = js.find("var %s = {" % var_name)
    if start < 0:
        return {}
    start = js.index("{", start)
    depth, i = 0, start
    while i < len(js):
        if js[i] == "{":
            depth += 1
        elif js[i] == "}":
            depth -= 1
            if depth == 0:
                break
        i += 1
    body = js[start + 1:i]
    out = {}
    for m in re.finditer(r'"([^"]+)"\s*:\s*"([^"]*)"', body):
        out[m.group(1)] = m.group(2)
    return out


def main() -> int:
    idx = os.path.join(SITE, "index.html")
    rep = os.path.join(SITE, "report.json")
    dis = os.path.join(SITE, "DISCLAIMER.txt")

    for p in (idx, rep, dis):
        if not os.path.exists(p):
            fail("缺少文件: " + os.path.relpath(p, ROOT))

    html = open(idx, encoding="utf-8").read()
    for i in REQUIRED_IDS:
        if f'id="{i}"' not in html:
            fail(f"index.html 缺少挂载点 id={i}")
    if "cdn." in html or "https://unpkg" in html or "cdnjs" in html:
        fail("index.html 引用了外部 CDN —— 必须保证离线可打开")
    # React 应用产物必须被引用（壳页只是壳）
    if 'src="app.js"' not in html:
        fail('index.html 没有引用 app.js —— 应用根本不会启动')
    if 'href="app.css"' not in html:
        fail('index.html 没有引用 app.css —— 页面会没有样式')

    # 应用产物存在且非空
    for name in FRONTEND_APP_FILES:
        p = os.path.join(SITE, name)
        if not os.path.exists(p):
            fail("缺少 " + name + " —— 应用产物没随站点发布")
        if os.path.getsize(p) < 1000:
            fail(name + " 体积异常小，可能是空文件")
    appjs = open(os.path.join(SITE, "app.js"), encoding="utf-8").read()

    # 报告读取路径：运行时降级（api/report → report.json → data.js）
    for token in ("api/report", "report.json", "data.js"):
        if token not in appjs:
            fail("app.js 里没有 %s —— 报告加载路径缺一环" % token)

    data = json.load(open(rep, encoding="utf-8"))
    for w in ("A", "B"):
        if w not in data.get("windows", {}):
            fail(f"report.json 缺少窗口 {w}")
    for s in ("disclaimer_zh", "disclaimer_en"):
        if not data.get(s):
            fail(f"report.json 缺少 {s}")
    for w in data["windows"].values():
        if not w.get("strategies"):
            fail("窗口 " + w.get("label", "?") + " 没有策略结果")

    d = open(dis, encoding="utf-8").read().strip()
    if len(d) < 50:
        fail("DISCLAIMER.txt 内容过短")

    # ---- 纯前端沙盒（GitHub Pages 上沙盒能跑的唯一原因）----
    for name in FRONTEND_SANDBOX_FILES:
        p = os.path.join(SITE, name)
        if not os.path.exists(p):
            fail("缺少 " + name + " —— 静态站上的沙盒没有它就是死的")
        if os.path.getsize(p) < 1000:
            fail(name + " 体积异常小，可能是空文件")

    for name in FRONTEND_SANDBOX_FILES:
        if f'src="{name}"' not in html:
            fail(f"index.html 没有引用 {name} —— 沙盒无法加载")

    # 离线兜底：双击 docs/index.html（file://）时 fetch 会被同源策略拦掉，
    # 必须能退回 data.js 里的 window.VLAB_REPORT。
    # README 与社交卡片都承诺了"可离线运行"，没有它这句话就是假的。
    # bundle 被 minify 过，函数名不可靠，所以**同时**查源码。
    loader = os.path.join(WEBAPP_SRC, "lib", "loadReport.js")
    if not os.path.exists(loader):
        fail("缺少 webapp/src/lib/loadReport.js —— 前端源码不全")
    src = open(loader, encoding="utf-8").read()
    for token in ("loadOfflineReport", "window.VLAB_REPORT", 's.src = "data.js"'):
        if token not in src:
            fail("webapp/src/lib/loadReport.js 里没有 %s —— "
                 "双击打开会显示「无法加载报告」" % token)
    if "window.VLAB_REPORT" not in appjs:
        fail("app.js 的兜底没有读取 window.VLAB_REPORT")
    djs = os.path.join(SITE, "data.js")
    if not os.path.exists(djs):
        fail("缺少 data.js —— 离线打开时没有数据可退回")
    else:
        head = open(djs, encoding="utf-8").read(200)
        if "window.VLAB_REPORT" not in head:
            fail("data.js 没有注入 window.VLAB_REPORT")

    # market.js 必须是合法的 JS 包装：window.VLAB_MARKET = {...};
    mjs = open(os.path.join(SITE, "market.js"), encoding="utf-8").read()
    if "window.VLAB_MARKET" not in mjs:
        fail("market.js 没有注入 window.VLAB_MARKET")
    if not mjs.rstrip().endswith(";"):
        fail("market.js 结尾缺少分号（JS 语法错误会让整个脚本不执行）")

    sjs = open(os.path.join(SITE, "sandbox.js"), encoding="utf-8").read()
    if "VLAB_SANDBOX" not in sjs:
        fail("sandbox.js 没有导出 VLAB_SANDBOX")

    # 解析 market.js，验证结构自洽（稀疏下标必须在范围内）
    try:
        payload = json.loads(mjs[mjs.index("{"):mjs.rindex("}") + 1])
    except (ValueError, IndexError) as exc:
        fail("market.js 不是合法的 JSON 包装: " + str(exc))
    n_dates = len(payload.get("dates", []))
    if n_dates < 1000:
        fail("market.js 的交易日轴过短: " + str(n_dates))
    for code, a in payload.get("assets", {}).items():
        if len(a.get("i", [])) != len(a.get("p", [])):
            fail("market.js 资产 " + code + " 的下标与价格长度不一致")
        if any(i < 0 or i >= n_dates for i in a.get("i", [])):
            fail("market.js 资产 " + code + " 的下标越界")

    # EN 模式的资产英文名：sandbox.js 的 NAME_EN 必须与 Python 端的
    # engine.ASSET_NAMES_EN 逐字一致（两份名表各写一遍，漂移了就对不上）
    sb_path = os.path.join(SITE, "sandbox.js")
    sb = open(sb_path, encoding="utf-8").read()
    js_names = _parse_js_name_map(sb, "NAME_EN")
    if not js_names:
        fail("sandbox.js 里找不到 NAME_EN 映射")
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from vlab import engine            # noqa: E402
    if js_names != engine.ASSET_NAMES_EN:
        only_py = {k: v for k, v in engine.ASSET_NAMES_EN.items()
                   if js_names.get(k) != v}
        only_js = {k: v for k, v in js_names.items()
                   if engine.ASSET_NAMES_EN.get(k) != v}
        fail("sandbox.js 的 NAME_EN 与 engine.ASSET_NAMES_EN 不一致："
             "仅 Python 有/不同的 %s；仅 JS 有/不同的 %s"
             % (only_py, only_js))

    n = sum(len(w["strategies"]) for w in data["windows"].values())

    # 溯源表的英文孪生：面板 EN 模式会**直接把它们显示出来**，
    # 缺一条英文名就等于英文页面上留一行没人解释的空白。
    rows = data.get("universe_table") or []
    if not rows:
        fail("站点产物里没有 universe_table（面板的溯源一节会空着）")
    cjk = re.compile(r"[\u4e00-\u9fff]")
    for r in rows:
        code = r.get("code")
        notes_en = r.get("notes_en") or []
        if len(r.get("notes") or []) != len(notes_en):
            fail("universe_table %s 的中英文备注条数对不上" % code)
        if (r.get("note_en") or "") != "; ".join(notes_en):
            fail("universe_table %s 的 note_en 与 notes_en 对不上" % code)
        for key in ("name_en", "class_en"):
            val = r.get(key) or ""
            if not val:
                fail("universe_table %s 缺 %s" % (code, key))
            if cjk.search(val):
                fail("universe_table %s 的 %s 里还有中文：%s" % (code, key, val))
        for note in notes_en:
            if cjk.search(note):
                fail("universe_table %s 的英文备注里还有中文：%s" % (code, note))
    for m in data.get("missing_assets") or []:
        if not m.get("reason_en"):
            fail("missing_assets %s 缺 reason_en" % m.get("code"))
        if cjk.search(m.get("reason_en") or ""):
            fail("missing_assets %s 的英文理由里还有中文" % m.get("code"))

    # 房产假设清单：面板要显示"结论是被什么撑起来的"，所以产物里必须有
    # 完整的假设行；**没参与计算的假设要标出来**，否则读者会以为卖出
    # 税费已经扣过了（它其实没有）。
    base = ((data.get("property") or {}).get("base") or {})
    arows = base.get("assumption_rows") or []
    if not arows:
        fail("站点产物里没有 property.base.assumption_rows"
             "（面板的假设清单会空着）")
    for row in arows:
        for key in ("key", "label_zh", "label_en", "kind"):
            if not row.get(key):
                fail("房产假设行缺 %s：%s" % (key, row.get("key")))
        if cjk.search(row.get("label_en") or ""):
            fail("房产假设 %s 的英文标签里还有中文" % row.get("key"))
        if not row.get("applied"):
            if not row.get("why_zh") or not row.get("why_en"):
                fail("房产假设 %s 标成未计入，却没说明为什么" % row.get("key"))
            if cjk.search(row.get("why_en") or ""):
                fail("房产假设 %s 的英文说明里还有中文" % row.get("key"))
    shown = {r.get("key") for r in arows}
    shown |= {r.get("value_en_key") for r in arows if r.get("value_en_key")}
    hidden = sorted(set(base.get("assumptions") or {}) - shown)
    if hidden:
        fail("房产假设清单漏了这些假设：%s" % hidden)

    # 模型设定：没有时间跨度和涨幅假设，面板上的"终值"没有意义。
    for scn in ("base", "steve"):
        s = (data.get("property") or {}).get(scn)
        if not s:
            continue
        mrows = {r.get("key"): r for r in (s.get("model_rows") or [])}
        for key in ("price_growth", "horizon_years", "period"):
            if key not in mrows:
                fail("property.%s 没有列出模型设定 %s" % (scn, key))
            else:
                row = mrows[key]
                if cjk.search(row.get("label_en") or ""):
                    fail("property.%s 的 %s 英文标签里还有中文" % (scn, key))
        if "period" in mrows:
            want = "%s → %s" % (s.get("start"), s.get("end"))
            if mrows["period"].get("value") != want:
                fail("property.%s 的投影区间写的是 %s，实际算的是 %s"
                     % (scn, mrows["period"].get("value"), want))
        if "price_growth" in mrows:
            if mrows["price_growth"].get("value") != s.get("price_growth"):
                fail("property.%s 的涨幅假设和实际用的不是同一个数" % scn)
        if "horizon_years" in mrows:
            if mrows["horizon_years"].get("value") != s.get("horizon_years"):
                fail("property.%s 的投影年数和实际用的不是同一个数" % scn)
        note_en = s.get("scenario_note_en") or ""
        if not note_en:
            fail("property.%s 的情景说明没有英文孪生（EN 模式会露中文）" % scn)
        elif cjk.search(note_en):
            fail("property.%s 的情景说明英文里还有中文" % scn)

    # 自证数据：网格搜索、先知基线、现金/汇率对照、成本假设。
    # 以前这些只躺在 report.json 里 —— 面板不读，站点读者看不到。
    demo = data.get("momentum_demo") or {}
    drows = demo.get("rows") or []
    if not drows:
        fail("站点产物里没有 momentum_demo.rows"
             "（面板的自证节会空着）")
    sel = [r for r in drows if "selected" in (r.get("roles") or [])]
    orc = [r for r in drows if "oracle" in (r.get("roles") or [])]
    if len(sel) != 1 or len(orc) != 1:
        fail("网格搜索必须恰好标出一行样本内选中、一行先知基线"
             "（实际 %d / %d）" % (len(sel), len(orc)))
    gap = demo.get("overfit_gap")
    if gap is None:
        fail("站点产物里没有 overfit_gap")
    else:
        want = (demo.get("oracle_oos_metric") or 0) - \
               (demo.get("selected_oos_metric") or 0)
        if abs(gap - want) > 1e-9:
            fail("overfit gap 是 %s，但 oracle − selected = %s"
                 % (gap, want))
    for lang in ("zh", "en"):
        s = demo.get("summary_%s" % lang) or ""
        if not s:
            fail("缺 momentum_demo.summary_%s" % lang)
        elif gap is not None and ("%.3f" % gap) not in s:
            fail("summary_%s 里没有 overfit gap 的真值 %.3f" % (lang, gap))
        if lang == "en" and cjk.search(s):
            fail("momentum_demo.summary_en 里还有中文")
    for lang in ("zh", "en"):
        s = demo.get("holdout_%s" % lang) or ""
        if not s:
            fail("缺 momentum_demo.holdout_%s" % lang)
        if lang == "en" and cjk.search(s):
            fail("momentum_demo.holdout_en 里还有中文")
    for section in ("cash_check", "fx_check"):
        chk = data.get(section) or {}
        if not chk.get("note_zh"):
            fail("%s 缺 note_zh" % section)
        en = chk.get("note_en") or ""
        if not en:
            fail("%s 缺 note_en（EN 模式会露中文）" % section)
        elif cjk.search(en):
            fail("%s 的英文说明里还有中文" % section)
    if data.get("fee_bps") is None or data.get("slip_bps") is None:
        fail("报告里没有 fee_bps / slip_bps（成本假设没披露）")

    print(f"✓ 站点产物校验通过：{n} 条策略曲线，双窗口，免责声明完整，零 CDN")
    print("✓ React 应用产物就绪：app.js / app.css 已随站点发布并被壳页引用")
    print(f"✓ 纯前端沙盒就绪：market.js（{n_dates} 个交易日）"
          f"+ sandbox.js，index.html 已引用")
    print("✓ 离线兜底就绪：file:// 打开时退回 data.js（window.VLAB_REPORT）")
    print("✓ 英文名齐备：切到 EN 模式后标的与策略都不再露中文")
    print(f"✓ 房产假设清单齐备：{len(arows)} 条假设逐条列出并标注是否计入")
    print(f"✓ 自证数据齐备：{len(drows)} 行网格搜索 + 先知基线 + "
          f"现金/汇率对照（overfit gap {gap:.3f}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
