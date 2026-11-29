#!/usr/bin/env node
/* node 对拍 / Node parity check.
 *
 * 目的
 * ----
 * 纯前端沙盒（``src/vlab/web/sandbox.js``）必须与 Python 引擎
 * （``src/vlab/engine.py``）给出**完全一致**的数字。同一份行情、
 * 同一组权重，如果前后端算出两个年化，那这个项目就没有存在价值 ——
 * 它自己的立意是"诚实的回测"。
 *
 * 做法
 * ----
 * 1. Python 端把"处理后的行情矩阵"与"参考回测结果"写成 JSON
 *    （``scripts/parity_fixture.py``）。
 * 2. node 端读同一份 fixture，用 sandbox.js 重跑，逐项断言。
 *
 * 用法::
 *
 *     python3 scripts/parity_fixture.py      # 生成 fixture
 *     node scripts/parity_check.js            # 断言一致
 *
 * 退出码 0 = 全部一致；非 0 = 有偏差（CI 会因此失败）。
 */
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.dirname(__dirname);
const FIXTURE = path.join(ROOT, "tests", "fixtures", "parity.json");
const SANDBOX_JS = path.join(ROOT, "src", "vlab", "web", "sandbox.js");

// ---- 断言收集（全部跑完再报错，而不是遇到第一个就退出） ----
const failures = [];
let checks = 0;

function ok(cond, msg) {
  checks++;
  if (!cond) failures.push(msg);
}

/** 数值比较：相对误差 1e-9 视为一致（浮点累加顺序差异容忍）。 */
function close(a, b, msg, tol) {
  checks++;
  const t = tol === undefined ? 1e-9 : tol;
  if (typeof a !== "number" || typeof b !== "number" || !isFinite(a) || !isFinite(b)) {
    failures.push(`${msg}: 非有限数 js=${a} py=${b}`);
    return;
  }
  const denom = Math.max(Math.abs(a), Math.abs(b), 1e-12);
  const rel = Math.abs(a - b) / denom;
  if (rel > t) {
    failures.push(`${msg}: js=${a} py=${b} rel=${rel.toExponential(3)} > ${t}`);
  }
}

function eq(a, b, msg) {
  checks++;
  if (a !== b) failures.push(`${msg}: js=${JSON.stringify(a)} py=${JSON.stringify(b)}`);
}

function loadSandbox() {
  const code = fs.readFileSync(SANDBOX_JS, "utf8");
  const sandbox = { module: { exports: {} }, console };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: SANDBOX_JS });
  return sandbox.module.exports;
}

function main() {
  // --json：机器可读输出（给 scripts/check_parity_count.py 用）。
  // 断言条数是**文档里会写出来的数字**，必须能被脚本可靠地读出来，
  // 而不是让另一个脚本去正则匹配中文句子。
  const asJson = process.argv.includes("--json");
  if (!fs.existsSync(FIXTURE)) {
    console.error(`✗ 缺少 fixture：${FIXTURE}\n  请先运行：python3 scripts/parity_fixture.py`);
    process.exit(2);
  }
  const fx = JSON.parse(fs.readFileSync(FIXTURE, "utf8"));
  const SB = loadSandbox();

  if (!asJson) console.log(`✓ 载入 sandbox.js（${fx.cases.length} 个用例）`);

  // ---- 1) 行情矩阵必须与 Python 端一致 ----
  const market = fx.market;
  eq(market.dates.length, fx.expected_dates_length, "market.dates 长度");

  // 稀疏矩阵还原出来的价格必须与 Python 的 processed series 逐位一致
  const mat = SB._internal.alignSparse(market, market.dates);
  fx.processed.forEach(([code, pts]) => {
    const col = mat[code];
    if (!col) { failures.push(`alignSparse 缺少 ${code}`); checks++; return; }
    pts.forEach(([idx, px]) => {
      close(col[idx], px, `alignSparse ${code}[${idx}]`, 1e-12);
    });
  });

  // ---- 2) 每个用例：跑 sandbox.js，与 Python 参考结果逐项对比 ----
  fx.cases.forEach((c) => {
    const opt = {
      window: c.window,
      rebal: c.rebal,
      cash0: c.cash0,
      feeBps: c.fee_bps,
      slipBps: c.slip_bps,
      splitRatio: c.split_ratio,
      cashApy: c.cash_apy
    };
    const js = SB.analyzeWeights(market, c.weights, opt);
    const py = c.expected;

    ok(js.ok === true, `${c.name}: js 未返回 ok（${js.error}）`);
    if (js.error) return;

    eq(js.window, py.window, `${c.name}: window`);
    eq(js.rebal, py.rebal, `${c.name}: rebal`);
    eq(js.trade_count, py.trade_count, `${c.name}: trade_count`);
    eq(js.scaled_to_one, py.scaled_to_one, `${c.name}: scaled_to_one`);
    eq(js.requested_total, py.requested_total, `${c.name}: requested_total`);
    close(js.cash_weight, py.cash_weight, `${c.name}: cash_weight`);
    close(js.investable_total, py.investable_total, `${c.name}: investable_total`);
    close(js.interest_earned, py.interest_earned, `${c.name}: interest_earned`, 1e-8);
    eq(JSON.stringify(js.not_listed.slice().sort()),
       JSON.stringify(py.not_listed.slice().sort()),
       `${c.name}: not_listed`);

    // 指标
    const mk = ["total", "cagr", "vol", "sharpe", "sortino", "maxdd",
                "calmar", "win_rate"];
    mk.forEach((k) => close(js.metrics[k], py.metrics[k], `${c.name}: metrics.${k}`));
    eq(js.metrics.maxdd_date, py.metrics.maxdd_date, `${c.name}: metrics.maxdd_date`);
    eq(js.metrics.start, py.metrics.start, `${c.name}: metrics.start`);
    eq(js.metrics.end, py.metrics.end, `${c.name}: metrics.end`);
    eq(js.metrics.days, py.metrics.days, `${c.name}: metrics.days`);

    // 曲线（降采样后）
    eq(js.curve.dates.length, py.curve.dates.length, `${c.name}: curve 点数`);
    eq(JSON.stringify(js.curve.dates), JSON.stringify(py.curve.dates),
       `${c.name}: curve.dates`);
    for (let i = 0; i < js.curve.eq.length; i++) {
      close(js.curve.eq[i], py.curve.eq[i], `${c.name}: curve.eq[${i}]`);
    }
    close(js.curve.final_eq, py.curve.final_eq, `${c.name}: curve.final_eq`);

    // 样本内 / 样本外
    if (py.holdout && js.holdout) {
      eq(js.holdout.split_date, py.holdout.split_date, `${c.name}: holdout.split_date`);
      eq(js.holdout.n_is, py.holdout.n_is, `${c.name}: holdout.n_is`);
      eq(js.holdout.n_oos, py.holdout.n_oos, `${c.name}: holdout.n_oos`);
      ["cagr", "vol", "sharpe", "sortino", "maxdd", "calmar", "total"]
        .forEach((k) => {
          close(js.holdout.is[k], py.holdout.is[k], `${c.name}: holdout.is.${k}`);
          close(js.holdout.oos[k], py.holdout.oos[k], `${c.name}: holdout.oos.${k}`);
        });
      close(js.holdout.degradation.cagr, py.holdout.degradation.cagr,
            `${c.name}: holdout.degradation.cagr`);
    } else {
      ok(!js.holdout && !py.holdout, `${c.name}: holdout 一致性（单边存在）`);
    }
  });

  // ---- 3) 边界语义必须一致（BUG-3 的教训）----
  // 注意：必须挑一个**两个标的都有价**的下标 —— 完整交易日轴的起点
  // （2001 年）时红利低波等标的尚未上市，取 mat[c][0] 会是 null，
  // 那是"当日无价"分支，不是"超额权重"分支。
  const mat2 = SB._internal.alignSparse(market, market.dates);
  let i0 = -1;
  for (let i = 0; i < market.dates.length; i++) {
    const a = mat2["sh510300"][i];
    const b = mat2["sh518880"][i];
    if (a !== null && a !== undefined && b !== null && b !== undefined) {
      i0 = i;
      break;
    }
  }
  ok(i0 >= 0, "应存在两个标的同时有价的交易日");
  // 超额权重留在现金，绝不归一化分配
  const nw = SB._internal.normalizeWeights({ "sh510300": 0.8, "sh518880": 0.8 },
                                          mat2, i0);
  const tot = Object.keys(nw).reduce((s, k) => s + nw[k], 0);
  close(tot, 1.0, "normalizeWeights: 超额权重应缩放到 1");
  // 当日无价资产被剔除
  const nw2 = SB._internal.normalizeWeights(
    { "sh510300": 0.5, "不存在的资产": 0.5 }, mat2, i0);
  eq(Object.keys(nw2).length, 1, "normalizeWeights: 应剔除未知资产");
  // 当日无价资产也应被剔除：
  // 取一个"红利低波(sh512890)尚未上市、但沪深300已有价"的下标 ——
  // 此时 sh512890 的权重必须被剔除，sh510300 保留。
  let iEarly = -1;
  for (let i = 0; i < market.dates.length; i++) {
    const a = mat2["sh510300"][i];
    const b = mat2["sh512890"][i];
    if (a !== null && a !== undefined && (b === null || b === undefined)) {
      iEarly = i;
      break;
    }
  }
  ok(iEarly >= 0, "应存在沪深300已上市而红利低波尚未上市的下标");
  const nw3 = SB._internal.normalizeWeights(
    { "sh510300": 0.5, "sh512890": 0.5 }, mat2, iEarly);
  eq(Object.keys(nw3).length, 1, "normalizeWeights: 应剔除当日无价资产");
  eq(Object.keys(nw3)[0], "sh510300",
     "normalizeWeights: 应保留当日有价的资产");

  // ---- 汇总 ----
  if (failures.length) {
    if (asJson) {
      console.log(JSON.stringify({ ok: false, checks, failures: failures.length,
                                    detail: failures.slice(0, 40) }));
    } else {
      console.error(`\n✗ 对拍失败：${failures.length}/${checks} 项不一致`);
      failures.slice(0, 40).forEach((f) => console.error("  · " + f));
      if (failures.length > 40) console.error(`  … 还有 ${failures.length - 40} 项`);
    }
    process.exit(1);
  }
  if (asJson) {
    console.log(JSON.stringify({ ok: true, checks, failures: 0 }));
  } else {
    console.log(`✓ 对拍通过：${checks} 项断言全部一致（Python 引擎 ≡ 浏览器 JS 引擎）`);
  }
}

main();
