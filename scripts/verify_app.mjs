import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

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

  // 3. Isolated Express server + disk persistence + backup/restore/clear tests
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

    const sbApi = await requestJson(baseUrl, "POST", "/api/sandbox", {
      weights: { sh511990: 0.5, sh518880: 0.5 },
      window: "A",
      rebal: "monthly",
      cash0: 1_000_000,
    });
    assert.equal(sbApi.status, 200);
    assert.ok(sbApi.body.metrics && Number.isFinite(sbApi.body.metrics.cagr));

    // Write protection check
    const unauth = await requestJson(baseUrl, "POST", "/api/v1/households", {
      name: "Unauthorized Test",
    });
    assert.equal(unauth.status, 401);

    const sess = await requestJson(baseUrl, "GET", "/api/v1/session");
    assert.equal(sess.status, 200);
    const token = sess.body.token;
    assert.ok(token, "Session endpoint must issue write token");
    const authHdr = { "X-VLAB-Token": token };

    // Create household -> asset -> valuation -> liability -> snapshot
    const hhRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/households",
      { name: "Verification Household", base_currency: "CNY" },
      authHdr,
    );
    assert.equal(hhRes.status, 200);
    const hhId = hhRes.body.household.id;

    const astRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/assets",
      { household_id: hhId, name: "Cash Reserve", asset_type: "cash", currency: "CNY" },
      authHdr,
    );
    assert.equal(astRes.status, 200);
    const astId = astRes.body.asset.id;

    const valRes = await requestJson(
      baseUrl,
      "POST",
      `/api/v1/assets/${astId}/valuations`,
      { valuation_date: "2026-12-01", amount: "150000" },
      authHdr,
    );
    assert.equal(valRes.status, 200);

    const liabRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/liabilities",
      { household_id: hhId, name: "Mortgage", currency: "CNY", outstanding_principal: "50000" },
      authHdr,
    );
    assert.equal(liabRes.status, 200);

    const overview = await requestJson(
      baseUrl,
      "GET",
      `/api/v1/wealth/overview?household_id=${encodeURIComponent(hhId)}&as_of=2026-12-01`,
    );
    assert.equal(overview.status, 200);
    assert.equal(overview.body.net_worth, "100000");

    const snapRes = await requestJson(
      baseUrl,
      "POST",
      "/api/v1/wealth/snapshots",
      { household_id: hhId, as_of: "2026-12-01" },
      authHdr,
    );
    assert.equal(snapRes.status, 200);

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

    console.log("All vlab verification checks passed.");
  } finally {
    await new Promise((resolve) => server.close(resolve));
    if (fs.existsSync(LEDGER_FILE)) fs.unlinkSync(LEDGER_FILE);
    const tmp = `${LEDGER_FILE}.tmp`;
    if (fs.existsSync(tmp)) fs.unlinkSync(tmp);
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
