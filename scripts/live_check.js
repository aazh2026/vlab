#!/usr/bin/env node
/* 对**真实公网地址**跑一遍浏览器实测。
 *
 * 与 browser_check.js 的区别：那个用本地静态服务器复现 Pages，
 * 这个直接打真实的 https://aazh2026.github.io/vlab/ ——
 * 验证的是"陌生人真正打开的那个 URL"。
 *
 * 用法: node scripts/live_check.js [url]
 */
"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawn } = require("child_process");

const ROOT = path.dirname(__dirname);
const { requireChrome } = require("./find_chrome");
const CHROME = requireChrome();
const URL_ = process.argv[2] || "https://aazh2026.github.io/vlab/";

const failures = [];
function check(cond, msg) {
  if (cond) console.log("  ✓ " + msg);
  else { console.log("  ✗ " + msg); failures.push(msg); }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function launchChrome(port, dir) {
  const proc = spawn(CHROME, [
    "--headless=new", "--remote-debugging-port=" + port,
    "--user-data-dir=" + dir, "--no-first-run", "--no-default-browser-check",
    "--disable-gpu", "--window-size=1440,2400", "about:blank",
  ], { stdio: ["ignore", "pipe", "pipe"] });
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (r.ok) return proc;
    } catch (e) {}
    await sleep(250);
  }
  throw new Error("Chrome 未就绪");
}

class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.pending = new Map(); }
  static async connect(url) {
    const ws = new WebSocket(url);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = () => rej(new Error("WS 失败")); });
    const c = new CDP(ws);
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && c.pending.has(m.id)) {
        const { resolve, reject } = c.pending.get(m.id);
        c.pending.delete(m.id);
        m.error ? reject(new Error(JSON.stringify(m.error))) : resolve(m.result);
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
        if (this.pending.has(id)) { this.pending.delete(id); reject(new Error("超时: " + method)); }
      }, 60000);
    });
  }
  async eval(expr) {
    const r = await this.send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error("页面异常: " + JSON.stringify(r.exceptionDetails.exception || r.exceptionDetails));
    return r.result.value;
  }
}

async function main() {
  console.log(`检查真实公网地址：${URL_}\n`);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vlab-live-"));
  const port = 9700 + Math.floor(Math.random() * 200);
  const proc = await launchChrome(port, dir);
  let cdp;
  try {
    const tgt = await (await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(URL_)}`, { method: "PUT" })).json();
    cdp = await CDP.connect(tgt.webSocketDebuggerUrl);
    await cdp.send("Runtime.enable");
    await cdp.send("Page.enable");

    for (let i = 0; i < 120; i++) {
      const ready = await cdp.eval("document.readyState === 'complete' && !!window.VLAB_SANDBOX").catch(() => false);
      if (ready) break;
      await sleep(250);
    }

    console.log("[1] 资源");
    check(await cdp.eval("typeof window.VLAB_SANDBOX === 'object'"), "sandbox.js 已加载");
    check(await cdp.eval("!!window.VLAB_MARKET"), "market.js 已加载");
    const nd = await cdp.eval("window.VLAB_MARKET ? window.VLAB_MARKET.dates.length : 0");
    check(nd > 4000, `行情矩阵交易日数 = ${nd}`);

    console.log("\n[2] 面板");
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
    check(await cdp.eval("document.querySelectorAll('.sb-asset').length") >= 20,
          "资产行数 >= 20");

    console.log("\n[3] 跑回测（公网静态站）");
    await cdp.eval("(function(){const b=[...document.querySelectorAll('button.sb-run')][0]; if(b)b.click(); return !!b;})()");
    await sleep(3500);
    const res = await cdp.eval(
      "(function(){ const S=window.VLAB_STATE; const s=S&&S.sb&&S.sb.result;" +
      " return s ? {ok:s.ok, err:s.error||null, mode:S.sb.mode," +
      " cagr:s.metrics&&s.metrics.cagr, maxdd:s.metrics&&s.metrics.maxdd," +
      " sharpe:s.metrics&&s.metrics.sharpe, sortino:s.metrics&&s.metrics.sortino," +
      " trades:s.trade_count," +
      " split:s.holdout&&s.holdout.split_date, n_is:s.holdout&&s.holdout.n_is," +
      " n_oos:s.holdout&&s.holdout.n_oos, cashW:s.cash_weight," +
      " curvePts:s.curve&&s.curve.dates.length, win:S.win," +
      " exp:S.data&&S.data.windows[S.win].strategies.steve.metrics," +
      " wStart:S.data&&S.data.windows[S.win].start," +
      " wEnd:S.data&&S.data.windows[S.win].end} : null; })()");
    check(res !== null, "返回了结果");
    if (res) {
      check(res.ok === true, "ok=true");
      check(!res.err, "无错误" + (res.err ? ": " + res.err : ""));
      check(res.mode === "frontend", "模式 = frontend（纯前端，公网无后端）");
      /* 期望值取自**同一份线上报告**里的 steve 策略，而不是写死常数。
         每日行情刷新会让年化/回撤/Sharpe 都轻微漂移，硬编码的数字
         第二天就会把 CI 弄红；而且这样比对更强：浏览器沙盒引擎的结果
         必须与站点随包发布的 Python 报告一致。 */
      const exp = res.exp || {};
      check(Math.abs(res.cagr - exp.cagr) < 1e-9,
            `年化 = ${(res.cagr * 100).toFixed(2)}%（报告 ${(exp.cagr * 100).toFixed(2)}%）`);
      check(Math.abs(res.maxdd - exp.maxdd) < 1e-9,
            `最大回撤 = ${(res.maxdd * 100).toFixed(2)}%（报告 ${(exp.maxdd * 100).toFixed(2)}%）`);
      check(Math.abs(res.sharpe - exp.sharpe) < 1e-9,
            `Sharpe = ${res.sharpe.toFixed(3)}（报告 ${exp.sharpe.toFixed(3)}）`);
      check(Math.abs(res.sortino - exp.sortino) < 1e-9,
            `Sortino = ${res.sortino.toFixed(3)}（报告 ${exp.sortino.toFixed(3)}）`);
      /* Sortino 必须不低于 Sharpe —— 正超额收益下这是恒真的，
         因为下行波动只统计负收益日，永远 ≤ 总波动。
         线上若出现 Sortino < Sharpe，说明分母又算错了。 */
      check(res.sortino >= res.sharpe - 1e-9,
            `Sortino(${res.sortino.toFixed(3)}) ≥ Sharpe(${res.sharpe.toFixed(3)})`);
      // 交易笔数会随数据增长而变，断言"量级合理"而不是钉死某个数
      check(Number.isInteger(res.trades) && res.trades > 10,
            `交易笔数 = ${res.trades}（正整数）`);
      // 切分日固定为样本内/外分界，不应超出窗口
      check(/^\d{4}-\d{2}-\d{2}$/.test(res.split) &&
            res.split > res.wStart && res.split < res.wEnd,
            `切分日 = ${res.split}（IS ${res.n_is}/OOS ${res.n_oos}）`);
      check(res.curvePts > 100, `曲线点数 = ${res.curvePts}`);
    }

    console.log("\n[4] 用户可见");
    const txt = await cdp.eval("(function(){const o=document.querySelector('.sb-out');return o?o.innerText.slice(0,800):'';})()");
    check(txt.length > 40, "结果区有文本");
    check(!/404|Failed to fetch|NetworkError|无法加载/i.test(txt), "结果区没有网络错误提示");
    // 公网是纯静态站 —— 「重建数据」按钮不该出现在那里
    const rbHidden = await cdp.eval(
      "(function(){const b=document.getElementById('btn-rebuild');" +
      " if(!b) return true; return b.hidden===true || b.style.display==='none'" +
      " || b.offsetParent===null;})()");
    check(rbHidden, "公网静态站上「重建数据」按钮已隐藏");
    // 沙盒模式徽标必须告诉用户数字是谁算的
    const badge = await cdp.eval(
      "(function(){const o=document.querySelector('.sb-out');" +
      " return o?o.innerText.slice(0,300):'';})()");
    check(/浏览器内|in-browser/i.test(badge), "结果区标注了「浏览器内」引擎");
    const shot = await cdp.send("Page.captureScreenshot", { format: "png" });
    const p = path.join(ROOT, "results", "sandbox-live.png");
    fs.mkdirSync(path.dirname(p), { recursive: true });
    fs.writeFileSync(p, Buffer.from(shot.data, "base64"));
    console.log(`  ✓ 截图：${p}`);

    // 沙盒面板单独截图（陌生人真正会盯着看的部分）
    await cdp.eval(
      "(function(){const g=document.querySelector('.sb-grid');" +
      " if(g) g.scrollIntoView({block:'start'}); return !!g;})()");
    await sleep(600);
    const box = await cdp.eval(
      "(function(){const g=document.querySelector('.sb-grid'); if(!g) return null;" +
      " const r=g.getBoundingClientRect();" +
      " return {x:Math.max(0,Math.round(r.left+window.scrollX)-12)," +
      " y:Math.max(0,Math.round(r.top+window.scrollY)-12)," +
      " w:Math.min(Math.round(r.width)+24,1440)," +
      " h:Math.min(Math.round(r.height)+24,2200)};})()");
    if (box && box.h > 20) {
      const s2 = await cdp.send("Page.captureScreenshot", {
        format: "png", captureBeyondViewport: true,
        clip: { x: box.x, y: box.y, width: box.w, height: box.h, scale: 1 },
      });
      const p2 = path.join(ROOT, "results", "sandbox-live-panel.png");
      fs.writeFileSync(p2, Buffer.from(s2.data, "base64"));
      console.log(`  ✓ 沙盒面板截图：${p2} (${box.w}x${box.h})`);
    }
  } finally {
    if (cdp) { try { cdp.ws.close(); } catch (e) {} }
    proc.kill("SIGKILL");
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) {}
  }
  if (failures.length) {
    console.error(`\n✗ 公网实测失败：${failures.length} 项`);
    failures.forEach((f) => console.error("  · " + f));
    process.exit(1);
  }
  console.log("\n✓ 公网实测通过：陌生人打开这个 URL，沙盒能跑，且数字与后端一致");
}

main().catch((e) => { console.error("✗ " + e.message); process.exit(1); });
