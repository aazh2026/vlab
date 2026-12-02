#!/usr/bin/env node
/* 后端模式回归检查：有后端时「重建数据」按钮**必须可见**。
 *
 * 与 browser_check.js 相反 —— 那个验证"无后端时隐藏"，
 * 这个验证"有后端时不要误隐藏"。两者一起才能说明
 * syncRebuildButton() 的逻辑是对的，而不是"反正都藏起来"。
 *
 * 用法（需要本地后端在跑）:
 *     node scripts/backend_check.js [http://127.0.0.1:8765/]
 */
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawn } = require("child_process");

const URL_ = process.argv[2] || "http://127.0.0.1:8765/";
const { requireChrome } = require("./find_chrome");
const CHROME = requireChrome();

const failures = [];
function check(c, m) {
  if (c) console.log("  ✓ " + m);
  else { console.log("  ✗ " + m); failures.push(m); }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function launch(port, dir) {
  const p = spawn(CHROME, ["--headless=new", "--remote-debugging-port=" + port,
    "--user-data-dir=" + dir, "--no-first-run", "--no-default-browser-check",
    "--disable-gpu", "--window-size=1440,2400", "about:blank"],
    { stdio: ["ignore", "pipe", "pipe"] });
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (r.ok) return p;
    } catch (e) {}
    await sleep(250);
  }
  throw new Error("Chrome 未就绪");
}

class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.p = new Map(); }
  static async connect(u) {
    const ws = new WebSocket(u);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error("WS")); });
    const c = new CDP(ws);
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && c.p.has(m.id)) {
        const { resolve, reject } = c.p.get(m.id);
        c.p.delete(m.id);
        m.error ? reject(new Error(JSON.stringify(m.error))) : resolve(m.result);
      }
    };
    return c;
  }
  send(method, params) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.p.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params: params || {} }));
      setTimeout(() => { if (this.p.has(id)) { this.p.delete(id); reject(new Error("超时 " + method)); } }, 60000);
    });
  }
  async eval(e) {
    const r = await this.send("Runtime.evaluate", { expression: e, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error("页面异常: " + JSON.stringify(r.exceptionDetails.exception || r.exceptionDetails));
    return r.result.value;
  }
}

async function main() {
  // 先确认后端真的活着，否则这个测试没有意义
  const probe = await fetch(URL_.replace(/\/$/, "") + "/api/universe?window=A").catch(() => null);
  if (!probe || !probe.ok) {
    console.error("✗ 后端不可用 —— 请先启动：PYTHONPATH=src python3 -m vlab serve --port 8765");
    process.exit(2);
  }
  console.log(`✓ 后端在线：${URL_}`);

  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vlab-be-"));
  const port = 9500 + Math.floor(Math.random() * 200);
  const proc = await launch(port, dir);
  let cdp;
  try {
    const t = await (await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(URL_)}`, { method: "PUT" })).json();
    cdp = await CDP.connect(t.webSocketDebuggerUrl);
    await cdp.send("Runtime.enable");
    await cdp.send("Page.enable");

    for (let i = 0; i < 100; i++) {
      if (await cdp.eval("!!window.VLAB_SANDBOX").catch(() => false)) break;
      await sleep(250);
    }
    // 等沙盒面板渲染 + 按钮同步完成
    for (let i = 0; i < 60; i++) {
      const ok = await cdp.eval("!!document.querySelector('.sb-grid')").catch(() => false);
      if (ok) break;
      await sleep(250);
    }
    await sleep(1200);

    console.log("\n[1] 有后端时「重建数据」必须可见");
    /* 按钮的可见性取决于前端探针 fetch("api/universe") 的结果，
     * 而那个请求要等后端把行情矩阵读完才回来 —— 后端刚启动时可能
     * 要好几秒。**只采样一次会 flaky**（实测第一次跑就误报过一次），
     * 所以这里轮询到「按钮已经决定好可见性」为止。 */
    const PROBE =
      "(function(){ const b=document.getElementById('btn-rebuild');" +
      " if(!b) return null; return {hidden:b.hidden, display:b.style.display," +
      " visible:b.offsetParent!==null}; })()";
    let vis = null;
    for (let i = 0; i < 40; i++) {
      vis = await cdp.eval(PROBE).catch(() => null);
      if (vis && vis.hidden !== true && vis.visible === true) break;
      await sleep(250);
    }
    check(vis !== null, "按钮存在");
    if (vis) {
      check(vis.hidden !== true, "按钮未 hidden");
      check(vis.visible === true, "按钮实际可见（offsetParent 非空）");
    }

    console.log("\n[2] 沙盒走后端引擎");
    let mode = null;
    for (let i = 0; i < 60; i++) {
      mode = await cdp.eval(
        "(function(){const S=window.VLAB_STATE;return S&&S.sb?S.sb.mode:null;})()").catch(() => null);
      if (mode) break;
      await sleep(250);
    }
    check(mode === "backend", `沙盒模式 = ${mode}（应为 backend）`);
    const cagr = await cdp.eval(
      "(function(){const S=window.VLAB_STATE;const r=S&&S.sb&&S.sb.result;" +
      "const exp=S&&S.data&&S.data.windows[S.win].strategies.steve.metrics;" +
      "return r&&r.metrics&&exp?{a:r.metrics.cagr,b:exp.cagr}:null;})()");
    check(cagr !== null && Math.abs(cagr.a - cagr.b) < 1e-9,
          `后端年化 = ${cagr ? (cagr.a * 100).toFixed(4) +
            "% vs 报告 " + (cagr.b * 100).toFixed(4) + "%" : "无"}`);

    console.log("\n[3] 后端模式下切到 EN 也不该露中文");
    await cdp.eval("(function(){document.getElementById('btn-lang').click();return true;})()");
    await sleep(1200);
    const en = await cdp.eval(
      "(function(){" +
      " const app=document.getElementById('app');" +
      " const txt=app?app.innerText:'';" +
      " const hits=(txt.match(/[\\u4e00-\\u9fff]+/g)||[]);" +
      " const rows=[].slice.call(document.querySelectorAll('.sb-asset .nm span:first-child'))" +
      "   .map(function(e){return e.textContent;}).slice(0,5);" +
      " return {n:hits.length, rows:rows};" +
      "})()");
    check(en.n === 0,
          `EN 模式下 #app 无残留中文（残留 ${en.n} 处）`);
    check(en.rows.length > 0 && en.rows.every(function (r) {
            return !/[\u4e00-\u9fff]/.test(r);
          }),
          `标的行显示英文名（${(en.rows || []).join(" / ")}）`);
    await cdp.eval("(function(){document.getElementById('btn-lang').click();return true;})()");
    await sleep(600);

    console.log("\n[4] market.js 由后端提供（不是 404）");
    const mj = await fetch(URL_.replace(/\/$/, "") + "/market.js").catch(() => null);
    check(!!mj && mj.ok, "GET /market.js -> " + (mj ? mj.status : "failed"));
    const sj = await fetch(URL_.replace(/\/$/, "") + "/sandbox.js").catch(() => null);
    check(!!sj && sj.ok, "GET /sandbox.js -> " + (sj ? sj.status : "failed"));
  } finally {
    if (cdp) { try { cdp.ws.close(); } catch (e) {} }
    proc.kill("SIGKILL");
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) {}
  }

  if (failures.length) {
    console.error(`\n✗ 后端模式检查失败：${failures.length} 项`);
    failures.forEach((f) => console.error("  · " + f));
    process.exit(1);
  }
  console.log("\n✓ 后端模式正常：按钮可见、沙盒走后端、静态资源可服务");
}

main().catch((e) => { console.error("✗ " + e.message); process.exit(1); });
