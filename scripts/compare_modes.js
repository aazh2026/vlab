/* 后端 vs 纯前端：同一组权重，两条路径的结果必须逐位一致。
 *
 * 用法: node scripts/compare_modes.js
 */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.dirname(__dirname);

function loadSandbox() {
  const code = fs.readFileSync(path.join(ROOT, "src/vlab/web/sandbox.js"), "utf8");
  const sb = { module: { exports: {} }, console };
  sb.globalThis = sb;
  vm.createContext(sb);
  vm.runInContext(code, sb);
  return sb.module.exports;
}

function loadMarket() {
  const txt = fs.readFileSync(path.join(ROOT, "site", "market.js"), "utf8");
  return JSON.parse(txt.slice(txt.indexOf("{"), txt.lastIndexOf("}") + 1));
}

const WEIGHTS = {
  "sh511990": 0.15, "sh511010": 0.20, "sh512890": 0.25, "usXLF.OQ": 0.05,
  "sh510300": 0.15, "sh513100": 0.05, "sh518880": 0.10, "usUUP.OQ": 0.05,
};
const OPT = { window: "A", rebal: "monthly", cash0: 1000000, splitRatio: 0.7, cashApy: 0 };

async function main() {
  const SB = loadSandbox();
  const market = loadMarket();

  const res = await fetch("http://127.0.0.1:8765/api/sandbox", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      weights: WEIGHTS, window: OPT.window, rebal: OPT.rebal,
      cash0: OPT.cash0, split_ratio: OPT.splitRatio, cash_apy: OPT.cashApy,
    }),
  });
  if (!res.ok) throw new Error("后端返回 HTTP " + res.status);
  const be = await res.json();
  const fe = SB.analyzeWeights(market, WEIGHTS, OPT);

  const rows = [];
  const cmp = (name, a, b) => {
    const rel = Math.abs(a - b) / Math.max(Math.abs(a), Math.abs(b), 1e-12);
    rows.push({ name, backend: a, frontend: b, rel });
  };
  ["total", "cagr", "vol", "sharpe", "sortino", "maxdd", "calmar", "win_rate"]
    .forEach((k) => cmp("metrics." + k, be.metrics[k], fe.metrics[k]));
  cmp("curve.final_eq", be.curve.final_eq, fe.curve.final_eq);
  cmp("cash_weight", be.cash_weight, fe.cash_weight);
  cmp("interest_earned", be.interest_earned, fe.interest_earned);
  cmp("holdout.is.cagr", be.holdout.is.cagr, fe.holdout.is.cagr);
  cmp("holdout.oos.cagr", be.holdout.oos.cagr, fe.holdout.oos.cagr);
  cmp("holdout.is.maxdd", be.holdout.is.maxdd, fe.holdout.is.maxdd);
  cmp("holdout.oos.maxdd", be.holdout.oos.maxdd, fe.holdout.oos.maxdd);

  let bad = 0;
  console.log("指标".padEnd(22) + "后端(Python)".padEnd(22) + "前端(JS)".padEnd(22) + "相对误差");
  rows.forEach((r) => {
    const flag = r.rel > 1e-9 ? "  ✗" : "";
    if (r.rel > 1e-9) bad++;
    console.log(
      r.name.padEnd(22) +
      String(r.backend).padEnd(22) +
      String(r.frontend).padEnd(22) +
      r.rel.toExponential(2) + flag
    );
  });

  console.log("");
  console.log(`后端 trade_count=${be.trade_count}  前端 trade_count=${fe.trade_count}`);
  console.log(`后端 split=${be.holdout.split_date}  前端 split=${fe.holdout.split_date}`);
  console.log(`后端 n_is=${be.holdout.n_is}/n_oos=${be.holdout.n_oos}  ` +
              `前端 n_is=${fe.holdout.n_is}/n_oos=${fe.holdout.n_oos}`);
  console.log(`曲线点数：后端 ${be.curve.dates.length}  前端 ${fe.curve.dates.length}`);

  if (be.trade_count !== fe.trade_count) { console.log("✗ trade_count 不一致"); bad++; }
  if (be.holdout.split_date !== fe.holdout.split_date) { console.log("✗ split_date 不一致"); bad++; }
  if (be.curve.dates.length !== fe.curve.dates.length) { console.log("✗ 曲线点数不一致"); bad++; }

  if (bad) { console.log(`\n✗ ${bad} 项不一致`); process.exit(1); }
  console.log("\n✓ 后端与纯前端结果完全一致 —— 静态站不会给出不同的数字");
}

main().catch((e) => { console.error("✗ " + e.message); process.exit(1); });
