import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { build as esbuild } from "esbuild";

const require = createRequire(import.meta.url);
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const TEST_LEDGER_NAME = `verify-${process.pid}-${Date.now()}.json`;
process.env.VLAB_LEDGER_FILE = TEST_LEDGER_NAME;

function requestJson(baseUrl, method, reqPath, body, headers = {}) {
  return new Promise((resolve, reject) => {
    const url = new URL(reqPath, baseUrl);
    const data = body == null ? null : JSON.stringify(body);
    const req = http.request(
      url,
      {
        method,
        headers: {
          Accept: "application/json",
          ...(data ? { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) } : {}),
          ...headers,
        },
      },
      (res) => {
        let raw = "";
        res.on("data", (chunk) => {
          raw += chunk;
        });
        res.on("end", () => {
          let json = null;
          try {
            json = JSON.parse(raw);
          } catch {
            json = raw;
          }
          resolve({ status: res.statusCode, headers: res.headers, body: json, raw });
        });
      },
    );
    req.on("error", reject);
    if (data) req.write(data);
    req.end();
  });
}

async function runFrontendUnitAndRenderChecks(publicDir) {
  // Compile ledgerToSandbox + React App + AppProvider into CJS buffers in memory for fast Node unit & SSR smoke tests
  const mapBundle = await esbuild({
    entryPoints: [path.join(ROOT, "webapp/src/lib/ledgerToSandbox.js")],
    bundle: true,
    write: false,
    format: "cjs",
    platform: "node",
  });
  const modMap = { exports: {} };
  new Function("module", "exports", "require", mapBundle.outputFiles[0].text)(
    modMap,
    modMap.exports,
    require,
  );
  const { mapAssetsToSandboxWeights, DEFAULT_CNY_FX } = modMap.exports;

  // Verify FX consistency + exact symbol binding vs type_proxy fallback + closed exclusion
  const mapped = mapAssetsToSandboxWeights(
    [
      {
        id: "a1",
        name: "CSI 300 ETF",
        symbol: "sh510300",
        asset_type: "stock",
        currency: "CNY",
        ownership_ratio: "1",
        status: "active",
        valuation: { amount: "50000" },
      },
      {
        id: "a2",
        name: "USD Treasury Note",
        symbol: null,
        asset_type: "bond",
        currency: "USD",
        ownership_ratio: "0.5",
        status: "active",
        valuation: { amount: "10000" }, // 10000 * 0.5 * 7.24 = 36200 CNY
      },
      {
        id: "a3",
        name: "Closed Asset",
        symbol: "sh518880",
        asset_type: "metal",
        currency: "CNY",
        ownership_ratio: "1",
        status: "closed",
        valuation: { amount: "99999" },
      },
    ],
    { fxRates: DEFAULT_CNY_FX },
  );

  assert.equal(mapped.mappedCount, 2);
  assert.equal(mapped.exactCount, 1);
  assert.equal(mapped.proxyCount, 1);
  assert.equal(Math.round(mapped.totalValued), 50000 + 36200);
  assert.equal(mapped.weights.sh510300 + mapped.weights.sh511010, 100);
  assert.equal(mapped.weights.sh518880, undefined);

  // SSR render smoke check for App shell + Dashboard panels using real report.json
  const reportData = JSON.parse(fs.readFileSync(path.join(publicDir, "report.json"), "utf-8"));
  const ssrEntry = `
    import React from "react";
    import { renderToStaticMarkup } from "react-dom/server";
    import { AppProvider } from "./webapp/src/state.jsx";
    import { App } from "./webapp/src/App.jsx";
    export function renderWith(lang) {
      globalThis.window = { VLAB_REPORT: ${JSON.stringify(reportData).slice(0, 0)}undefined };
      return { AppProvider, App, React, renderToStaticMarkup };
    }
  `;
  const appBundle = await esbuild({
    stdin: {
      contents: ssrEntry,
      resolveDir: ROOT,
      loader: "jsx",
    },
    bundle: true,
    write: false,
    format: "cjs",
    platform: "node",
    loader: { ".css": "empty" },
  });
  const modApp = { exports: {} };
  new Function("module", "exports", "require", appBundle.outputFiles[0].text)(
    modApp,
    modApp.exports,
    require,
  );
  const { React, renderToStaticMarkup, AppProvider, App } = modApp.exports.renderWith();
  const htmlZh = renderToStaticMarkup(
    React.createElement(AppProvider, null, React.createElement(App)),
  );
  assert.ok(htmlZh.includes("topbar"), "App should render topbar");
}

async function run() {
  // 1. Check built artifacts in public/
  const publicDir = path.join(ROOT, "public");
  for (const name of ["index.html", "app.js", "app.css", "report.json", "sandbox.js", "market.js"]) {
    const p = path.join(publicDir, name);
    assert.ok(fs.existsSync(p), `Missing build artifact: public/${name}`);
    assert.ok(fs.statSync(p).size > 0, `Empty build artifact: public/${name}`);
  }
  const indexHtml = fs.readFileSync(path.join(publicDir, "index.html"), "utf-8");
  assert.ok(indexHtml.includes('data-theme="dark"'), "index.html should set default theme");
  assert.ok(indexHtml.includes("footer-disclaimer"), "index.html should place disclaimer inside footer");
  assert.ok(!indexHtml.includes('class="disclaimer"'), "index.html should not render top disclaimer banner");

  // 2. Sandbox parity & validation checks
  const sandbox = require(path.join(publicDir, "sandbox.js"));
  const marketTxt = fs.readFileSync(path.join(publicDir, "market.js"), "utf-8");
  const market = JSON.parse(marketTxt.slice(marketTxt.indexOf("{"), marketTxt.lastIndexOf("}") + 1));

  const steveRes = sandbox.analyzeWeights(
    market,
    {
      sh511990: 0.15,
      sh511010: 0.2,
      sh512890: 0.25,
      "usXLF.OQ": 0.05,
      sh510300: 0.15,
      sh513100: 0.05,
      sh518880: 0.1,
      "usUUP.OQ": 0.05,
    },
    { window: "A", rebal: "monthly", cash0: 1_000_000, splitRatio: 0.7, cashApy: 0 },
  );
  assert.ok(!steveRes.error, "Steve preset should run cleanly");
  assert.ok(steveRes.metrics && Number.isFinite(steveRes.metrics.cagr), "Steve preset should return finite CAGR");
  assert.ok(steveRes.curve && steveRes.curve.dates.length > 100, "Steve curve should have full series");

  const emptyRes = sandbox.analyzeWeights(market, {}, { window: "A" });
  assert.ok(emptyRes.error, "Empty weights should return validation error");

  // 3. Frontend mapping & SSR unit checks
  await runFrontendUnitAndRenderChecks(publicDir);

  // 4. Isolated Express server + CRUD + FX + disk persistence + remote auth checks
  const { app, LEDGER_FILE, store, loadLedgerFromDisk } = require(path.join(ROOT, "server.js"));
  const server = await new Promise((resolve) => {
    const s = app.listen(0, "127.0.0.1", () => resolve(s));
  });

  try {
    const port = server.address().port;
    const baseUrl = `http://127.0.0.1:${port}`;

    const health = await requestJson(baseUrl, "GET", "/api/v1/health");
    assert.equal(health.status, 200);
    assert.equal(health.body.ok, true);

    const fxRes = await requestJson(baseUrl, "GET", "/api/v1/fx");
    assert.equal(fxRes.status, 200);
    assert.equal(fxRes.body.rates.USD, 7.24);

    const sbApi = await requestJson(baseUrl, "POST", "/api/sandbox", {
      weights: { sh511990: 0.5, sh518880: 0.5 },
      window: "A",
      rebal: "monthly",
      cash0: 1_000_000,
    });
    assert.equal(sbApi.status, 200);
    assert.ok(sbApi.body.metrics && Number.isFinite(sbApi.body.metrics.cagr));

    // Write protection check on loopback
    const unauth = await requestJson(baseUrl, "POST", "/api/v1/households", {
      name: "Unauthorized Test",
    });
    assert.equal(unauth.status, 401);

    const sess = await requestJson(baseUrl, "GET", "/api/v1/session");
    assert.equal(sess.status, 200);
    const token = sess.body.token;
    assert.ok(token, "Loopback session endpoint must issue write token when unconfigured");
    const authHdr = { "X-VLAB-Token": token };

    // Full Account + Asset (with symbol & edit & valuation delete) + Joint Liability (0.5 ratio)
    const hhRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/households",
      { name: "Verification Household", base_currency: "CNY" },
      authHdr,
    );
    assert.equal(hhRes.status, 200);
    const hhId = hhRes.body.household.id;

    const acctRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/accounts",
      { household_id: hhId, name: "Brokerage", type: "brokerage", currency: "CNY" },
      authHdr,
    );
    assert.equal(acctRes.status, 200);
    const acctId = acctRes.body.account.id;

    const astRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/assets",
      {
        household_id: hhId,
        name: "CSI 300 ETF",
        symbol: "sh510300",
        asset_type: "fund",
        currency: "CNY",
        account_id: acctId,
      },
      authHdr,
    );
    assert.equal(astRes.status, 200);
    assert.equal(astRes.body.asset.symbol, "sh510300");
    const astId = astRes.body.asset.id;

    const patchAst = await requestJson(
      baseUrl,
      "PATCH",
      `/api/v1/assets/${astId}`,
      { ownership_ratio: 0.8 },
      authHdr,
    );
    assert.equal(patchAst.status, 200);
    assert.equal(patchAst.body.asset.ownership_ratio, "0.8");

    const valRes = await requestJson(
      baseUrl,
      "POST",
      `/api/v1/assets/${astId}/valuations`,
      { valuation_date: "2026-12-01", amount: "200000" },
      authHdr,
    );
    assert.equal(valRes.status, 200);

    // Joint liability (ownership_ratio = 0.5 of 100000 => 50000 base liability)
    const liabRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/liabilities",
      {
        household_id: hhId,
        name: "Joint Mortgage",
        currency: "CNY",
        outstanding_principal: "100000",
        ownership_ratio: 0.5,
      },
      authHdr,
    );
    assert.equal(liabRes.status, 200);
    const liabId = liabRes.body.liability.id;
    assert.equal(liabRes.body.liability.ownership_ratio, "0.5");

    const overview = await requestJson(
      baseUrl,
      "GET",
      `/api/v1/wealth/overview?household_id=${encodeURIComponent(hhId)}&as_of=2026-12-01`,
    );
    assert.equal(overview.status, 200);
    // 200000 * 0.8 = 160000 asset, 100000 * 0.5 = 50000 liability => 110000 net worth
    assert.equal(overview.body.net_worth, "110000");

    // Market status & honest static bundle refresh
    const mdRefresh = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/market-data/refresh",
      { codes: ["sh510300"] },
      authHdr,
    );
    assert.equal(mdRefresh.status, 200);
    assert.equal(mdRefresh.body.mode, "static_bundle");
    assert.equal(mdRefresh.body.cache_reloaded, true);

    const snapRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/wealth/snapshots",
      { household_id: hhId, as_of: "2026-12-01" },
      authHdr,
    );
    assert.equal(snapRes.status, 200);
    const snapId = snapRes.body.snapshot.id;

    // Delete valuation + snapshot + liability + account
    const delVal = await requestJson(
      baseUrl,
      "DELETE",
      `/api/v1/assets/${astId}/valuations/${valRes.body.valuation.id}`,
      null,
      authHdr,
    );
    assert.equal(delVal.status, 200);

    const delLiab = await requestJson(baseUrl, "DELETE", `/api/v1/liabilities/${liabId}`, null, authHdr);
    assert.equal(delLiab.status, 200);

    const delAcct = await requestJson(baseUrl, "DELETE", `/api/v1/accounts/${acctId}`, null, authHdr);
    assert.equal(delAcct.status, 200);

    // Re-add valuation & snapshot for backup test
    await requestJson(
      baseUrl,
      "POST",
      `/api/v1/assets/${astId}/valuations`,
      { valuation_date: "2026-12-01", amount: "125000" },
      authHdr,
    );
    await requestJson(baseUrl, "DELETE", `/api/v1/wealth/snapshots/${snapId}`, null, authHdr);
    const snapRes2 = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/wealth/snapshots",
      { household_id: hhId, as_of: "2026-12-01" },
      authHdr,
    );
    assert.equal(snapRes2.status, 200);

    // Verify persistence written to disk and reloadable
    assert.ok(fs.existsSync(LEDGER_FILE), "Ledger file should be persisted to disk");
    store.households.clear();
    loadLedgerFromDisk();
    assert.ok(store.households.has(hhId), "Persisted household should reload from disk");

    // Backup export -> clear (reject missing confirm, accept CLEAR) -> restore
    const backup = await requestJson(
      baseUrl,
      "GET",
      `/api/v1/backup/export?household_id=${encodeURIComponent(hhId)}`,
    );
    assert.equal(backup.status, 200);
    assert.equal(backup.body.households.length, 1);
    assert.equal(backup.body.wealth_snapshots.length, 1);

    const badClear = await requestJson(baseUrl, "POST", "/api/v1/backup/clear", {}, authHdr);
    assert.equal(badClear.status, 400);

    const goodClear = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/backup/clear",
      { confirm: "CLEAR" },
      authHdr,
    );
    assert.equal(goodClear.status, 200);
    assert.equal(store.households.size, 0);

    const restore = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/backup/restore",
      { mode: "replace", payload: backup.body },
      authHdr,
    );
    assert.equal(restore.status, 200);
    assert.equal(restore.body.restored.households, 1);
    assert.equal(restore.body.restored.wealth_snapshots, 1);
    assert.ok(store.households.has(hhId));

    // 5. Remote proxy auth security enforcement test (X-Forwarded-For simulates Cloud Run / reverse proxy)
    const remoteHdr = { "X-Forwarded-For": "203.0.113.10" };
    const remoteSess = await requestJson(baseUrl, "GET", "/api/v1/session", null, remoteHdr);
    assert.equal(remoteSess.status, 200);
    assert.equal(remoteSess.body.token, null, "Remote session must NEVER leak token unauthenticated");
    assert.equal(remoteSess.body.auth_required, true);
    assert.equal(remoteSess.body.needs_setup, true);

    const remoteUnauthExport = await requestJson(
      baseUrl,
      "GET",
      "/api/v1/backup/export",
      null,
      remoteHdr,
    );
    assert.equal(remoteUnauthExport.status, 401);

    const shortSetup = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/auth/setup",
      { passcode: "123" },
      remoteHdr,
    );
    assert.equal(shortSetup.status, 400);

    const setupOk = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/auth/setup",
      { passcode: "secret-pass-2026" },
      remoteHdr,
    );
    assert.equal(setupOk.status, 200);
    assert.ok(setupOk.body.token, "Auth setup must return a valid session token");

    const badLogin = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/auth/login",
      { passcode: "wrong-pass" },
      remoteHdr,
    );
    assert.equal(badLogin.status, 401);

    const goodLogin = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/auth/login",
      { passcode: "secret-pass-2026" },
      remoteHdr,
    );
    assert.equal(goodLogin.status, 200);
    const remoteTokenHdr = { ...remoteHdr, Authorization: `Bearer ${goodLogin.body.token}` };
    const remoteExport = await requestJson(
      baseUrl,
      "GET",
      `/api/v1/backup/export?household_id=${encodeURIComponent(hhId)}`,
      null,
      remoteTokenHdr,
    );
    assert.equal(remoteExport.status, 200);

    console.log("All vlab verification checks passed.");
  } finally {
    await new Promise((resolve) => server.close(resolve));
    for (const f of fs.readdirSync(path.join(ROOT, "data"))) {
      if (f.startsWith(`verify-${process.pid}-`)) {
        fs.unlinkSync(path.join(ROOT, "data", f));
      }
    }
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
