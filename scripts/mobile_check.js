#!/usr/bin/env node
/* 移动端可用性检查 / Mobile usability check.
 *
 * 陌生人很可能是在手机点开这个链接的（V2EX / 即刻 / 知乎都是手机流量
 * 为主）。如果沙盒在窄屏上横向溢出、按钮点不到，那再好的引擎也白搭。
 *
 * 用法: node scripts/mobile_check.js [url]
 */
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawn } = require("child_process");
const { requireChrome, headlessFlags } = require("./find_chrome");

const ROOT = path.dirname(__dirname);
const CHROME = requireChrome();
const URL_ = process.argv[2] || "file://" + path.join(ROOT, "docs", "index.html");

const failures = [];
function check(c, m) {
  if (c) console.log("  ✓ " + m);
  else { console.log("  ✗ " + m); failures.push(m); }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function launch(port, dir) {
  const p = spawn(CHROME, [...headlessFlags(),
    "--remote-debugging-port=" + port, "--user-data-dir=" + dir,
    "--window-size=390,844", "about:blank"], { stdio: ["ignore", "pipe", "pipe"] });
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
  if (typeof WebSocket === "undefined") {
    console.error(`✗ 需要 Node ≥ 21（当前 ${process.version}）`);
    process.exit(3);
  }
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vlab-m-"));
  const port = 9100 + Math.floor(Math.random() * 300);
  const proc = await launch(port, dir);
  let cdp;
  try {
    const t = await (await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(URL_)}`, { method: "PUT" })).json();
    cdp = await CDP.connect(t.webSocketDebuggerUrl);
    await cdp.send("Runtime.enable");
    await cdp.send("Page.enable");
    // 模拟 iPhone 12/13 视口 + DPR 2
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 390, height: 844, deviceScaleFactor: 2, mobile: true,
    });

    for (let i = 0; i < 120; i++) {
      const ok = await cdp.eval(
        "document.readyState==='complete' && !!document.querySelector('.sb-grid')"
      ).catch(() => false);
      if (ok) break;
      await sleep(250);
    }
    // 等自动回测出结果
    for (let i = 0; i < 60; i++) {
      const has = await cdp.eval(
        "!!(window.VLAB_STATE && window.VLAB_STATE.sb && window.VLAB_STATE.sb.result)").catch(() => false);
      if (has) break;
      await sleep(250);
    }

    console.log("移动端视口 390×844：");
    const m = await cdp.eval(
      "(function(){ const de=document.documentElement;" +
      " return { scrollW:de.scrollWidth, clientW:de.clientWidth," +
      "  overflow: de.scrollWidth - de.clientWidth }; })()");
    check(m.overflow <= 2,
          `无横向溢出（scrollWidth ${m.scrollW} vs clientWidth ${m.clientW}，差 ${m.overflow}px）`);

    /* Phase 6 新增的四个视图也得逐个过这一关 ——
       回测面板不溢出，不代表账本/导入中心/数据中心/设置不溢出。
       窄屏上的宽表必须自己横向滚（.tbl-wrap），
       而不是把整页撑出横向滚动条。 */
    const VIEWS = ["dashboard", "ledger", "import", "data", "settings"];
    for (const [idx, vid] of VIEWS.entries()) {
      await cdp.eval(
        "(function(){ const b=document.querySelectorAll('.viewnav button')[" + idx + "];" +
        " if(b) b.click(); return !!b; })()");
      await sleep(600);
      const vm = await cdp.eval(
        "(function(){ const de=document.documentElement;" +
        " return { s:de.scrollWidth, c:de.clientWidth }; })()");
      check(vm.s - vm.c <= 2,
            `「${vid}」视图无横向溢出（差 ${vm.s - vm.c}px）`);
    }
    await cdp.eval(
      "(function(){ const b=document.querySelectorAll('.viewnav button')[0];" +
      " if(b) b.click(); return true; })()");
    await sleep(500);

    const sb = await cdp.eval(
      "(function(){ const g=document.querySelector('.sb-grid');" +
      " if(!g) return null; const cs=getComputedStyle(g);" +
      " return { cols: cs.gridTemplateColumns, w: g.getBoundingClientRect().width }; })()");
    check(sb !== null, "沙盒面板存在");
    if (sb) {
      // 窄屏应为单列
      const nCols = sb.cols.trim().split(/\s+/).length;
      check(nCols === 1, `窄屏单列布局（实际 ${nCols} 列：${sb.cols}）`);
    }

    const runBtn = await cdp.eval(
      "(function(){ const b=document.querySelector('button.sb-run');" +
      " if(!b) return null; const r=b.getBoundingClientRect();" +
      " return {w:r.width, h:r.height, visible:r.width>0&&r.height>0}; })()");
    check(!!runBtn && runBtn.visible && runBtn.h >= 36,
          `「跑回测」按钮可点（${runBtn ? Math.round(runBtn.w) + "×" + Math.round(runBtn.h) : "无"}）`);

    // 如果是从本地文件打开的，必须真的走了离线兜底 ——
    // 否则"断网也能打开"这句话随时会再变成假的。
    if (URL_.startsWith("file://")) {
      const off = await cdp.eval("!!(window.VLAB_STATE && window.VLAB_STATE.offline)");
      check(off, "file:// 打开时命中离线兜底（S.offline === true）");
    }

    /* 期望值取自**同一份站点产物里的报告**，而不是硬编码常数 ——
       每日行情刷新会让年化漂移，写死的 7.8716% 第二天就会把 CI 弄红。
       这样断言反而更强：浏览器沙盒引擎算出的数，必须与随站点发布的
       Python 报告一致。 */
    const result = await cdp.eval(
      "(function(){const S=window.VLAB_STATE;const r=S&&S.sb&&S.sb.result;" +
      "const exp=S&&S.data&&S.data.windows[S.win].strategies.steve.metrics;" +
      "return r&&r.metrics&&exp?{cagr:r.metrics.cagr,exp:exp.cagr," +
      "mode:S.sb.mode}:null;})()");
    check(result !== null && Math.abs(result.cagr - result.exp) < 1e-9,
          `移动端也跑出正确结果（${result ? (result.cagr * 100).toFixed(2) +
            "% vs 报告 " + (result.exp * 100).toFixed(2) + "%" : "无"}）`);

    const shot = await cdp.send("Page.captureScreenshot", { format: "png" });
    const p = path.join(ROOT, "results", "mobile.png");
    fs.mkdirSync(path.dirname(p), { recursive: true });
    fs.writeFileSync(p, Buffer.from(shot.data, "base64"));
    console.log(`  ✓ 截图：${p}`);
  } finally {
    if (cdp) { try { cdp.ws.close(); } catch (e) {} }
    proc.kill("SIGKILL");
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) {}
  }
  if (failures.length) {
    console.error(`\n✗ 移动端检查失败：${failures.length} 项`);
    failures.forEach((f) => console.error("  · " + f));
    process.exit(1);
  }
  console.log("\n✓ 移动端可用：无横向溢出、单列布局、按钮可点、结果正确");
}

main().catch((e) => { console.error("✗ " + e.message); process.exit(1); });
