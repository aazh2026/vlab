#!/usr/bin/env node
/* 静态站沙盒端到端实测 / End-to-end browser test for the static-site sandbox.
 *
 * 为什么需要这个
 * --------------
 * node 对拍证明了「JS 引擎 ≡ Python 引擎」，但**没有**证明：
 *   · 静态站上 ``<script src="market.js">`` 真的能加载
 *   · 面板真的会渲染出沙盒面板
 *   · 点「跑回测」真的出结果（而不是一个 404 报错）
 *
 * 这三件事恰恰是 GitHub Pages 上"陌生人看到的东西"。
 * 所以这里用一个**纯静态** HTTP 服务器（没有任何 API 路由）
 * 托管 site/，然后用真实 Chrome 跑一遍 —— 复现陌生人的环境。
 *
 * 用法::
 *     node scripts/browser_check.js [--headful]
 */
"use strict";

const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const os = require("os");

const ROOT = path.dirname(__dirname);
// 优先用构建中间产物 site/；没有就退回**已提交的** docs/
// （docs/ 才是 Pages 真正发布的那份，也是 CI 上唯一存在的）。
// 这样脚本在干净的 clone 上也能直接跑，不需要先 build。
const SITE = (() => {
  const built = path.join(ROOT, "site");
  const published = path.join(ROOT, "docs");
  if (fs.existsSync(path.join(built, "index.html"))) return built;
  return published;
})();
const { requireChrome, headlessFlags } = require("./find_chrome");
const CHROME = requireChrome();
const HEADFUL = process.argv.includes("--headful");

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
};

function startStaticServer() {
  // 关键：**只有静态文件**，没有任何 /api/* 路由。
  // 这精确复现 GitHub Pages 的行为 —— 沙盒必须靠纯前端路径跑起来。
  const srv = http.createServer((req, res) => {
    let p = decodeURIComponent(req.url.split("?")[0]);
    if (p === "/") p = "/index.html";
    const f = path.join(SITE, p);
    if (!f.startsWith(SITE) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) {
      res.writeHead(404, { "Content-Type": "text/plain" });
      res.end("not found: " + p);
      return;
    }
    res.writeHead(200, {
      "Content-Type": MIME[path.extname(f)] || "application/octet-stream",
    });
    fs.createReadStream(f).pipe(res);
  });
  return new Promise((resolve) => {
    srv.listen(0, "127.0.0.1", () => resolve(srv));
  });
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function launchChrome(port, userDataDir, attempt = 1) {
  const proc = spawn(CHROME, [
    ...headlessFlags(),
    "--remote-debugging-port=" + port,
    "--user-data-dir=" + userDataDir,
    "--window-size=1440,2400",
    "about:blank",
  ], { stdio: ["ignore", "pipe", "pipe"] });

  let stderr = "";
  if (proc.stderr) proc.stderr.on("data", (d) => { stderr += d.toString(); });

  // 等 DevTools 端点就绪。
  // CI 上 Chrome 偶尔起得慢（一次实测 15 秒还没就绪），所以：
  //   · 等到 30 秒而不是 15 秒；
  //   · 一旦 Chrome 自己退出了就别再干等；
  //   · 失败重来一次（换个端口和新的用户目录）。
  for (let i = 0; i < 120; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (r.ok) return { proc, info: await r.json(), port };
    } catch (e) { /* 还没起来 */ }
    if (proc.exitCode !== null) break;  // Chrome 已经死了，等下去没意义
    await sleep(250);
  }
  try { proc.kill("SIGKILL"); } catch (e) { /* 已经没了 */ }
  const tail = stderr.trim().split("\n").slice(-5).join(" | ");
  if (attempt < 2) {
    console.warn(`! Chrome 第 ${attempt} 次没就绪（${tail || "无 stderr 输出"}），换端口重来一次`);
    const again = fs.mkdtempSync(path.join(os.tmpdir(), "vlab-chrome-"));
    return launchChrome(port + 1, again, attempt + 1);
  }
  throw new Error("Chrome DevTools 未就绪：" + (tail || "无 stderr 输出"));
}

/** 极简 CDP 客户端（node 26 自带 WebSocket，零依赖）。 */
class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.pending = new Map(); this.events = []; }
  static async connect(url) {
    const ws = new WebSocket(url);
    await new Promise((res, rej) => {
      ws.onopen = res;
      ws.onerror = (e) => rej(new Error("WS 连接失败"));
    });
    const c = new CDP(ws);
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && c.pending.has(msg.id)) {
        const { resolve, reject } = c.pending.get(msg.id);
        c.pending.delete(msg.id);
        msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
      } else if (msg.method) {
        // 记录页面侧事件（异常 / console 错误），用于"页面不能报错"断言
        c.events.push(msg);
      }
    };
    return c;
  }
  send(method, params) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params: params || {} }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error("CDP 超时: " + method));
        }
      }, 60000);
    });
  }
  async eval(expr) {
    const r = await this.send("Runtime.evaluate", {
      expression: expr,
      returnByValue: true,
      awaitPromise: true,
    });
    if (r.exceptionDetails) {
      throw new Error("页面异常: " + JSON.stringify(r.exceptionDetails.exception || r.exceptionDetails));
    }
    return r.result.value;
  }
  close() { try { this.ws.close(); } catch (e) {} }
}

const failures = [];
function check(cond, msg) {
  if (cond) console.log("  ✓ " + msg);
  else { console.log("  ✗ " + msg); failures.push(msg); }
}

async function main() {
  // 全局 WebSocket 是 Node ≥ 21 才有的（CDP 客户端依赖它）。
  // 提前给出可操作的错误，而不是在深处抛 "WebSocket is not defined"。
  if (typeof WebSocket === "undefined") {
    console.error(
      `✗ 当前 Node ${process.version} 没有全局 WebSocket（需要 Node ≥ 21）。\n` +
      "  请升级 Node，或用 nvm use 22 后重跑。"
    );
    process.exit(3);
  }
  if (!fs.existsSync(path.join(SITE, "market.js"))) {
    console.error("✗ 缺少 site/market.js —— 请先运行 python3 scripts/build_site.py");
    process.exit(2);
  }
  const srv = await startStaticServer();
  const siteUrl = `http://127.0.0.1:${srv.address().port}/`;
  console.log(`✓ 纯静态服务器（无任何 /api 路由）：${siteUrl}`);

  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "vlab-chrome-"));
  const cdpPort = 9333 + Math.floor(Math.random() * 400);
  const { proc, port } = await launchChrome(cdpPort, userDataDir);

  let cdp;
  try {
    // 新开一个标签页指向静态站
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(siteUrl)}`, { method: "PUT" })).json();
    cdp = await CDP.connect(targets.webSocketDebuggerUrl);
    await cdp.send("Runtime.enable");
    await cdp.send("Page.enable");

    // 等页面加载完
    for (let i = 0; i < 80; i++) {
      const ready = await cdp.eval("document.readyState === 'complete' && !!window.VLAB_SANDBOX");
      if (ready) break;
      await sleep(250);
    }

    console.log("\n[0] 页面不能有未捕获异常");
    // 陌生人打开页面时，控制台里不应该有红色报错。
    // 特别注意：静态站上 fetch("api/sandbox") 会 404 —— 但如果代码
    // 忘了 catch，就会抛 unhandled rejection，看起来像"页面坏了"。
    const exceptions = cdp.events.filter(
      (e) => e.method === "Runtime.exceptionThrown");
    check(exceptions.length === 0,
          "无未捕获异常" + (exceptions.length
            ? "：" + JSON.stringify(exceptions[0].params.exceptionDetails.exception.description || "").slice(0, 200)
            : ""));

    console.log("\n[1] 资源加载");
    check(await cdp.eval("typeof window.VLAB_SANDBOX === 'object'"),
          "sandbox.js 已加载（window.VLAB_SANDBOX 存在）");
    check(await cdp.eval("!!window.VLAB_MARKET"),
          "market.js 已加载（window.VLAB_MARKET 存在）");
    const nDates = await cdp.eval("window.VLAB_MARKET ? window.VLAB_MARKET.dates.length : 0");
    check(nDates > 4000, `行情矩阵交易日数 = ${nDates}（> 4000）`);

    console.log("\n[2] 面板渲染");
    // 面板是异步渲染的（load() → fetch report.json → render），
    // 必须等到 .sb-grid 真的出现，不能只等 readyState。
    let rendered = false;
    for (let i = 0; i < 80; i++) {
      rendered = await cdp.eval(
        "!!document.querySelector('.sb-grid') && document.querySelectorAll('.sb-asset').length >= 20"
      ).catch(() => false);
      if (rendered) break;
      await sleep(250);
    }
    check(rendered, "沙盒面板已渲染（.sb-grid + 20 个资产行）");
    const nAssetRows = await cdp.eval(
      "document.querySelectorAll('.sb-asset').length");
    check(nAssetRows >= 20, `资产行数 = ${nAssetRows}（>= 20）`);

    console.log("\n[2b] 打开即用（不需要点任何东西）");
    // 沙盒应该**自动**跑一次 —— 陌生人落地就能看到结果。
    let autoResult = null;
    for (let i = 0; i < 60; i++) {
      autoResult = await cdp.eval(
        "(function(){ const S=window.VLAB_STATE; const s=S&&S.sb&&S.sb.result;" +
        " return s ? {ok:!!s.ok, mode:S.sb.mode, cagr:s.metrics&&s.metrics.cagr} : null; })()"
      ).catch(() => null);
      if (autoResult) break;
      await sleep(250);
    }
    check(autoResult !== null, "沙盒自动出结果（未点击任何按钮）");
    if (autoResult) {
      check(autoResult.ok === true, "自动结果 ok=true");
      check(autoResult.mode === "frontend", "自动结果模式 = frontend");
      check(typeof autoResult.cagr === "number",
            `自动结果年化 = ${(autoResult.cagr * 100).toFixed(2)}%`);
    }
    // 顶部 CTA 必须存在且可点
    const cta = await cdp.eval(
      "(function(){ const b=document.getElementById('btn-sandbox');" +
      " return b ? {text:b.textContent.trim(), visible:b.offsetParent!==null} : null; })()");
    check(cta !== null, "顶部 CTA 按钮存在");
    if (cta) {
      check(cta.visible, "顶部 CTA 可见");
      check(/试一试|Try your own/.test(cta.text), `CTA 文案 = "${cta.text}"`);
    }
    check(await cdp.eval("!!document.getElementById('sandbox')"),
          "沙盒面板有 id=sandbox（可被外链定位）");

    console.log("\n[2c] 无后端时不留骗人的控件");
    // 「重建数据」按钮在静态站上必然 404 —— 必须隐藏，而不是让用户
    // 点一个什么都不会发生的按钮。
    let rebuildHidden = false;
    for (let i = 0; i < 40; i++) {
      rebuildHidden = await cdp.eval(
        "(function(){ const b=document.getElementById('btn-rebuild');" +
        " if(!b) return false;" +
        " return b.hidden === true || b.style.display === 'none' ||" +
        "        b.offsetParent === null; })()"
      ).catch(() => false);
      if (rebuildHidden) break;
      await sleep(200);
    }
    check(rebuildHidden, "静态站上「重建数据」按钮已隐藏（无后端时不该可点）");

    console.log("\n[3] 改权重 → 重跑（静态站无后端）");
    // 先确认后端确实不可用 —— 否则这个测试就没测到纯前端路径
    const backendDead = await cdp.eval(
      "(async () => { try { const r = await fetch('api/sandbox', {method:'POST'," +
      "headers:{'Content-Type':'application/json'},body:'{}'}); return !r.ok; }" +
      " catch(e) { return true; } })()");
    check(backendDead === true, "确认后端不可用（模拟 GitHub Pages）");

    // 改一个权重，再点「跑回测」—— 验证改权重 → 结果会变
    const before = await cdp.eval(
      "window.VLAB_STATE.sb.result.metrics.cagr");
    await cdp.eval(
      "(function(){ const inp=document.querySelector('.sb-asset input');" +
      " inp.value='60'; inp.dispatchEvent(new Event('input',{bubbles:true}));" +
      " return true; })()");
    await sleep(300);
    await cdp.eval(
      "(function(){ const b=[...document.querySelectorAll('button.sb-run')][0];" +
      " if(!b) return 'no-button'; b.click(); return 'clicked'; })()");
    await sleep(2500);

    const res = await cdp.eval(
      "(function(){ const S = window.VLAB_STATE; const s = S && S.sb && S.sb.result;" +
      " return s ? {ok: s.ok, err: s.error||null, mode: S.sb.mode," +
      " cagr: s.metrics && s.metrics.cagr, maxdd: s.metrics && s.metrics.maxdd," +
      " sharpe: s.metrics && s.metrics.sharpe, trades: s.trade_count," +
      " split: s.holdout && s.holdout.split_date," +
      " n_is: s.holdout && s.holdout.n_is, n_oos: s.holdout && s.holdout.n_oos," +
      " notListed: (s.not_listed||[]).length," +
      " cashW: s.cash_weight, interest: s.interest_earned," +
      " curvePts: s.curve && s.curve.dates.length} : null; })()");

    check(res !== null, "沙盒返回了结果对象");
    if (res) {
      check(res.ok === true, "结果 ok=true（没有错误）");
      check(!res.err, "没有错误信息" + (res.err ? ": " + res.err : ""));
      check(res.mode === "frontend", "运行模式 = frontend（纯前端）");
      check(typeof res.cagr === "number" && isFinite(res.cagr),
            `年化收益 = ${(res.cagr * 100).toFixed(2)}%`);
      check(typeof res.maxdd === "number" && isFinite(res.maxdd),
            `最大回撤 = ${(res.maxdd * 100).toFixed(2)}%`);
      check(typeof res.sharpe === "number", `Sharpe = ${res.sharpe.toFixed(3)}`);
      check(res.trades > 0, `交易笔数 = ${res.trades}`);
      check(res.curvePts > 100, `曲线点数 = ${res.curvePts}`);
      check(!!res.split, `样本内/外切分日 = ${res.split}（IS ${res.n_is} / OOS ${res.n_oos}）`);
      check(res.cashW >= 0, `现金权重 = ${(res.cashW * 100).toFixed(1)}%`);
      check(res.notListed === 0, "Steve 配置下无未上市标的");
      // 改了权重，结果必须跟着变 —— 否则"可交互"是假的
      check(res.cagr !== before,
            `改权重后结果确实变了（${(before * 100).toFixed(2)}% → ${(res.cagr * 100).toFixed(2)}%）`);
    }

    console.log("\n[4] 渲染检查（用户看到的东西）");
    const visible = await cdp.eval(
      "(function(){ const o=document.querySelector('.sb-out');" +
      " return o ? o.innerText.slice(0,600) : ''; })()");
    check(visible.length > 40, "结果区有可见文本");
    check(/CAGR|年化/i.test(visible), "结果区显示年化收益");
    check(/Sharpe/i.test(visible), "结果区显示 Sharpe");
    const hasErrBox = await cdp.eval(
      "!!document.querySelector('.sb-out .sb-msg.err')");
    check(!hasErrBox, "结果区没有错误提示框");

    console.log("\n[4b] 中英文切换");
    const zhTitle = await cdp.eval(
      "(function(){const h=document.querySelector('#sandbox h2');return h?h.textContent.trim():'';})()");

    // 房产面板：结论是被哪些假设撑起来的，读者必须看得见。
    // 以前这一节只给结论、不给假设，读者无从判断"持房占优"是不是
    // 一组未核验的占位数字撑出来的。
    const PROP_ASM_JS =
      "(function(){ const p=document.getElementById('prop');" +
      " if(!p) return {ok:false,rows:0,txt:''};" +
      " let rows=0;" +
      " p.querySelectorAll('table').forEach(function(tb){" +
      "   const th=tb.querySelector('thead th');" +
      "   if(th && /假设|Assumption/i.test(th.textContent))" +
      "     rows += tb.querySelectorAll('tbody tr').length; });" +
      " return {ok:true,rows:rows,txt:p.innerText.slice(0,4000)};})()";
    const propAsmZh = await cdp.eval(PROP_ASM_JS);
    check(propAsmZh.ok, "面板上有「持币 vs 持房」这一节");
    check(propAsmZh.rows >= 10,
          `房产假设清单行数 = ${propAsmZh.rows}（>= 10）`);
    check(/假设清单/.test(propAsmZh.txt), "房产面板列出了假设清单");
    check(/未计入/.test(propAsmZh.txt),
          "没有参与的假设被明确标成「未计入」");
    // "终值"必须带时间跨度：没有它，面板上的数字就没有覆盖区间
    check(/投影区间/.test(propAsmZh.txt) &&
          /\d{4}-\d{2}-\d{2}\s*→\s*\d{4}-\d{2}-\d{2}/.test(propAsmZh.txt),
          "房产面板写明了投影区间（从哪天到哪天）");
    check(/模型设定/.test(propAsmZh.txt),
          "房产面板列出了模型设定（房价涨幅假设、投影年数）");
    // 报告里写着"这是外推，不是预测"，面板以前把它丢了
    check(/持币侧|外推/.test(propAsmZh.txt),
          "房产面板显示了持币侧情景说明（外推声明）");
    // 自证面板：网格搜索、先知基线、overfit gap、现金/汇率对照。
    // 这些数字以前**只存在于报告 JSON 里**，站点读者一个都看不到 ——
    // README 把「overfit gap 与先知基线」写成卖点，页面上却空着。
    const SELF_JS =
      "(function(){ const p=document.getElementById('selfcheck');" +
      " if(!p) return {ok:false,rows:0,txt:''};" +
      " const trs=p.querySelectorAll('table.dt tbody tr');" +
      " return {ok:true,rows:trs.length,txt:p.innerText.slice(0,2000)};})()";
    const selfZh = await cdp.eval(SELF_JS);
    check(selfZh.ok, "面板上有「自证」这一节");
    check(selfZh.rows >= 3, `网格搜索行数 = ${selfZh.rows}（>= 3）`);
    check(/overfit gap/i.test(selfZh.txt),
          "自证面板写明了 overfit gap（参数选择带来的运气）");
    check(/先知基线|oracle/i.test(selfZh.txt),
          "自证面板标出了先知基线（样本外上界）");
    check(/佣金|滑点|commission|slippage/i.test(selfZh.txt),
          "自证面板写明了成本假设（佣金/滑点）");
    check(/现金计息|cash interest/i.test(selfZh.txt),
          "自证面板显示了现金计息对照");
    check(/汇率换算|FX conversion/i.test(selfZh.txt),
          "自证面板显示了汇率换算对照");

    await cdp.eval("(function(){document.getElementById('btn-lang').click();return true;})()");
    await sleep(900);
    const enTitle = await cdp.eval(
      "(function(){const h=document.querySelector('#sandbox h2');return h?h.textContent.trim():'';})()");
    check(enTitle !== zhTitle,
          `切换语言后面板标题确实变了（"${zhTitle.slice(0, 20)}…" → "${enTitle.slice(0, 20)}…"）`);
    const langAttr = await cdp.eval("document.documentElement.lang");
    check(langAttr === "en", `html lang 切到 en（实际 ${langAttr}）`);

    // 数据溯源：面板以前只给结论、不给数据来源。
    // 这一节要真的渲染出来（20 行资产、每行的可用起点），否则
    // "站点告诉陌生人数据从哪来"这件事就又只是文档里的一句话。
    const prov = await cdp.eval(
      "(function(){ const p=document.getElementById('data');" +
      " if(!p) return {ok:false,rows:0,txt:''};" +
      " const trs=p.querySelectorAll('table.dt tbody tr');" +
      " return {ok:true,rows:trs.length,txt:p.innerText.slice(0,400)};})()");
    check(prov.ok, "面板上有「数据来源与覆盖」这一节");
    check(prov.rows >= 20, `溯源表行数 = ${prov.rows}（>= 20）`);
    check(/usable|可用/i.test(prov.txt), "溯源表里写明了每个标的的可用起点");
    const provEn = await cdp.eval(
      "(function(){ const p=document.getElementById('data');" +
      " return p ? p.innerText.slice(0,600) : '';})()");
    check(/Data provenance/i.test(provEn),
          "切到 EN 后溯源节的标题是英文");

    // 同一套假设清单在 EN 模式下也必须是英文的
    const propAsmEn = await cdp.eval(PROP_ASM_JS);
    check(propAsmEn.rows >= 10,
          `EN 模式下房产假设清单行数 = ${propAsmEn.rows}（>= 10）`);
    check(/Assumptions behind/i.test(propAsmEn.txt),
          "切到 EN 后房产假设清单的标题是英文");
    check(/not applied/i.test(propAsmEn.txt),
          "EN 模式下没参与的假设标成 not applied");
    check(/Projection window/i.test(propAsmEn.txt) &&
          /\d{4}-\d{2}-\d{2}\s*→\s*\d{4}-\d{2}-\d{2}/.test(propAsmEn.txt),
          "EN 模式下房产面板也写明了投影区间");
    check(/Model settings/i.test(propAsmEn.txt),
          "EN 模式下房产面板列出了模型设定");
    check(/extrapolat|money-market rate/i.test(propAsmEn.txt),
          "EN 模式下显示了持币侧情景说明（外推声明）");

    const selfEn = await cdp.eval(SELF_JS);
    check(/Self-check/i.test(selfEn.txt),
          "切到 EN 后自证节的标题是英文");
    check(/oracle baseline/i.test(selfEn.txt),
          "EN 模式下标出了 oracle baseline");
    check(/commission|slippage/i.test(selfEn.txt),
          "EN 模式下写明了成本假设");
    check(/cash interest/i.test(selfEn.txt),
          "EN 模式下显示了现金计息对照");
    check(/FX conversion/i.test(selfEn.txt),
          "EN 模式下显示了汇率换算对照");

    // EN 模式下，动态渲染区不该再出现中文 —— 否则英文读者看到的是半场翻译
    const cjk = await cdp.eval(
      "(function(){" +
      " const app=document.getElementById('app');" +
      " const txt=app?app.innerText:'';" +
      " const hits=(txt.match(/[\\u4e00-\\u9fff]+/g)||[]);" +
      " const where=[];" +
      " if(hits.length){" +
      "   document.querySelectorAll('#app *').forEach(function(e){" +
      "     if(e.children.length) return;" +
      "     var t2=e.textContent||'';" +
      "     if(!/[\\u4e00-\\u9fff]/.test(t2)) return;" +
      "     var sec=e.closest('.panel'); var h=sec&&sec.querySelector('h2');" +
      "     var tag=(e.tagName||'')+'.'+(e.className||'');" +
      "     where.push(((h?h.textContent.trim().slice(0,16):'?')+' › '+tag+' = '+t2.trim().slice(0,28)));" +
      "   });" +
      " }" +
      " return {n:hits.length, sample:hits.slice(0,8).join(' | '), where:where.slice(0,12)};" +
      "})()");
    check(cjk.n === 0,
          `EN 模式下没有残留中文（残留 ${cjk.n} 处${cjk.n ? "：" + (cjk.where || []).join(" ; ") : ""}）`);

    // Phase 6 新增的四个视图也必须过同一道 i18n 守卫。
    // 回测面板过了不代表账本/导入中心/数据中心/设置过了 —— 那四个视图
    // 是新写的，第一次被真实浏览器逐个打开就是这里。
    // （用户自己输入的中文不算：那是用户的数据，不是没翻译的界面。）
    const VIEW_IDS = ["dashboard", "ledger", "import", "data", "settings"];
    for (const [idx, vid] of VIEW_IDS.entries()) {
      await cdp.eval(
        "(function(){ const btns=[...document.querySelectorAll('.viewnav button')];" +
        " const b=btns[" + idx + "];" +
        " if(b) b.click(); return !!b; })()");
      await sleep(700);
      const vcjk = await cdp.eval(
        "(function(){" +
        " const app=document.getElementById('app');" +
        " const hits=(app?app.innerText:'').match(/[\\u4e00-\\u9fff]+/g)||[];" +
        " const where=[];" +
        " if(hits.length){" +
        "   document.querySelectorAll('#app *').forEach(function(e){" +
        "     if(e.children.length) return;" +
        "     if(e.closest('input,textarea,select,option')) return;" +
        "     const t2=e.textContent||'';" +
        "     if(!/[\\u4e00-\\u9fff]/.test(t2)) return;" +
        "     where.push((e.tagName||'')+'.'+(e.className||'')+' = '+t2.trim().slice(0,28));" +
        "   });" +
        " }" +
        " return {n:hits.length, where:where.slice(0,6)};})()");
      check(vcjk.n === 0,
            `EN 模式下「${vid}」视图没有残留中文（残留 ${vcjk.n} 处${
              vcjk.n ? "：" + (vcjk.where || []).join(" ; ") : ""}）`);
    }
    // 回到回测面板，后面的断言都基于它
    await cdp.eval(
      "(function(){ const btns=[...document.querySelectorAll('.viewnav button')];" +
      " if(btns[0]) btns[0].click(); return true; })()");
    await sleep(500);

    // 切回来，确认能双向工作
    await cdp.eval("(function(){document.getElementById('btn-lang').click();return true;})()");
    await sleep(900);
    const backTitle = await cdp.eval(
      "(function(){const h=document.querySelector('#sandbox h2');return h?h.textContent.trim():'';})()");
    check(backTitle === zhTitle, "切回中文后标题恢复");

    console.log("\n[4c] 交互全程无未捕获异常");
    const exc2 = cdp.events.filter((e) => e.method === "Runtime.exceptionThrown");
    check(exc2.length === 0,
          "交互后仍无未捕获异常" + (exc2.length
            ? "：" + JSON.stringify(exc2[0].params.exceptionDetails.exception.description || "").slice(0, 200)
            : ""));

    console.log("\n[4d] 所有主要面板都渲染了（页面没有半截坏掉）");
    const panelInfo = await cdp.eval(
      "(function(){ const ps=document.querySelectorAll('.panel');" +
      " const hs=[...document.querySelectorAll('.panel h2')].map(h=>h.textContent);" +
      " return {n:ps.length, hs:hs}; })()");
    check(panelInfo.n >= 8, `面板数量 = ${panelInfo.n}（>= 8）`);
    [["持币 vs 持房", "Cash vs House"], ["自定义策略沙盒", "Custom strategy"],
     ["净值曲线", "Equity"], ["回撤曲线", "Drawdown"], ["年度收益", "Yearly"]]
      .forEach(([zh]) => {
        const found = panelInfo.hs.some((h) => h.indexOf(zh) !== -1);
        check(found, `面板「${zh}」已渲染`);
      });

    console.log("\n[4e] 方法论段落由数据现算，不是写死的字面量");
    const meth = await cdp.eval(
      "(function(){ const rows=[...document.querySelectorAll('.meth')];" +
      " return {n:rows.length, first:rows.length?rows[0].textContent:''}; })()");
    check(meth.n >= 6, `方法论条目 = ${meth.n}（>= 6）`);
    // 曾经这里写死「样本内夏普 0.50 → 样本外 0.89，未见衰减」，
    // 而沙盒面板同时算出 -0.254 —— 同屏两个结论。现在必须现算。
    check(meth.first.indexOf("0.50") === -1 && meth.first.indexOf("0.89") === -1,
      "方法论第一条不含历史写死的 0.50 / 0.89");
    check(/切在 \d{4}-\d{2}-\d{2}/.test(meth.first),
      "方法论第一条给出了实际切分日（现算）");

    console.log("\n[5] 截图");
    const shot = await cdp.send("Page.captureScreenshot", { format: "png" });
    const shotPath = path.join(ROOT, "results", "sandbox-static.png");
    fs.mkdirSync(path.dirname(shotPath), { recursive: true });
    fs.writeFileSync(shotPath, Buffer.from(shot.data, "base64"));
    console.log(`  ✓ 全页截图已保存：${shotPath}`);

    // 单独截沙盒面板 —— 这是陌生人真正会盯着看的部分。
    // 用**页面绝对坐标**（getBoundingClientRect + scrollY），
    // 否则滚动后 clip 会截到错误的位置。
    await cdp.eval(
      "(function(){ const g=document.querySelector('.sb-grid');" +
      " if(g) g.scrollIntoView({block:'start', inline:'nearest'});" +
      " return !!g; })()");
    await sleep(600);
    const box = await cdp.eval(
      "(function(){ const g=document.querySelector('.sb-grid');" +
      " if(!g) return null; const r=g.getBoundingClientRect();" +
      " return {x:Math.max(0,Math.round(r.left + window.scrollX)-12)," +
      " y:Math.max(0,Math.round(r.top + window.scrollY)-12)," +
      " w:Math.min(Math.round(r.width)+24, 1440)," +
      " h:Math.min(Math.round(r.height)+24, 2200)}; })()");
    if (box && box.h > 20) {
      const shot2 = await cdp.send("Page.captureScreenshot", {
        format: "png",
        captureBeyondViewport: true,
        clip: { x: box.x, y: box.y, width: box.w, height: box.h, scale: 1 },
      });
      const shot2Path = path.join(ROOT, "results", "sandbox-panel.png");
      fs.writeFileSync(shot2Path, Buffer.from(shot2.data, "base64"));
      console.log(`  ✓ 沙盒面板截图已保存：${shot2Path} (${box.w}x${box.h})`);
    } else {
      console.log("  ! 沙盒面板尺寸异常，跳过面板截图");
    }

    // 数据溯源表的截图 —— 这一节是给人看的证据
    // （每个标的真正能用的起点在哪天、哪一段被裁掉了）。
    await cdp.eval(
      "(function(){ const g=document.getElementById('data');" +
      " if(g) g.scrollIntoView({block:'start', inline:'nearest'});" +
      " return !!g; })()");
    await sleep(400);
    const dbox = await cdp.eval(
      "(function(){ const g=document.getElementById('data');" +
      " if(!g) return null; const r=g.getBoundingClientRect();" +
      " return {x:Math.max(0,Math.round(r.left + window.scrollX)-12)," +
      " y:Math.max(0,Math.round(r.top + window.scrollY)-12)," +
      " w:Math.min(Math.round(r.width)+24, 1440)," +
      " h:Math.min(Math.round(r.height)+24, 2200)}; })()");
    if (dbox && dbox.h > 20) {
      const shot3 = await cdp.send("Page.captureScreenshot", {
        format: "png",
        captureBeyondViewport: true,
        clip: { x: dbox.x, y: dbox.y, width: dbox.w, height: dbox.h, scale: 1 },
      });
      const shot3Path = path.join(ROOT, "results", "data-panel.png");
      fs.writeFileSync(shot3Path, Buffer.from(shot3.data, "base64"));
      console.log(`  ✓ 溯源面板截图已保存：${shot3Path} (${dbox.w}x${dbox.h})`);
    } else {
      console.log("  ! 溯源面板尺寸异常，跳过面板截图");
    }

    // 房产假设清单：单独截一张，肉眼能看出表格有没有排版问题
    const pbox = await cdp.eval(
      "(function(){ const p=document.getElementById('prop');" +
      " if(!p) return null;" +
      " let tb=null;" +
      " p.querySelectorAll('table').forEach(function(t){" +
      "   const th=t.querySelector('thead th');" +
      "   if(!tb && th && /假设|Assumption/i.test(th.textContent)) tb=t; });" +
      " if(!tb) return null;" +
      " tb.scrollIntoView({block:'center', inline:'nearest'});" +
      " const r=tb.getBoundingClientRect();" +
      " return {x:Math.max(0,Math.round(r.left + window.scrollX)-12)," +
      " y:Math.max(0,Math.round(r.top + window.scrollY)-12)," +
      " w:Math.min(Math.round(r.width)+24, 1440)," +
      " h:Math.min(Math.round(r.height)+24, 1400)}; })()");
    if (pbox && pbox.h > 20) {
      const shot4 = await cdp.send("Page.captureScreenshot", {
        format: "png",
        captureBeyondViewport: true,
        clip: { x: pbox.x, y: pbox.y, width: pbox.w, height: pbox.h, scale: 1 },
      });
      const shot4Path = path.join(ROOT, "results", "property-assumptions.png");
      fs.writeFileSync(shot4Path, Buffer.from(shot4.data, "base64"));
      console.log(`  ✓ 房产假设清单截图已保存：${shot4Path} (${pbox.w}x${pbox.h})`);
    } else {
      console.log("  ! 房产假设清单未找到，跳过截图");
    }

    // 自证面板：网格搜索 + 结论句，单独截一张
    const sbox = await cdp.eval(
      "(function(){ const p=document.getElementById('selfcheck');" +
      " if(!p) return null;" +
      " p.scrollIntoView({block:'center', inline:'nearest'});" +
      " const r=p.getBoundingClientRect();" +
      " return {x:Math.max(0,Math.round(r.left + window.scrollX)-12)," +
      " y:Math.max(0,Math.round(r.top + window.scrollY)-12)," +
      " w:Math.min(Math.round(r.width)+24, 1440)," +
      " h:Math.min(Math.round(r.height)+24, 1400)}; })()");
    if (sbox && sbox.h > 20) {
      const shot5 = await cdp.send("Page.captureScreenshot", {
        format: "png",
        captureBeyondViewport: true,
        clip: { x: sbox.x, y: sbox.y, width: sbox.w, height: sbox.h, scale: 1 },
      });
      const shot5Path = path.join(ROOT, "results", "self-check-panel.png");
      fs.writeFileSync(shot5Path, Buffer.from(shot5.data, "base64"));
      console.log(`  ✓ 自证面板截图已保存：${shot5Path} (${sbox.w}x${sbox.h})`);
    } else {
      console.log("  ! 自证面板未找到，跳过截图");
    }

  } finally {
    if (cdp) cdp.close();
    proc.kill("SIGKILL");
    srv.close();
    try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch (e) {}
  }

  if (failures.length) {
    console.error(`\n✗ 浏览器实测失败：${failures.length} 项`);
    failures.forEach((f) => console.error("  · " + f));
    process.exit(1);
  }
  console.log("\n✓ 浏览器实测全部通过：静态站沙盒在无后端环境下可正常回测");
}

main().catch((e) => { console.error("✗ " + e.message); process.exit(1); });
