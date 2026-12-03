const fs = require("node:fs");
const path = require("node:path");
const express = require("express");
const {
  ApiError,
  ASSET_TYPE_ALIASES,
  newId,
  todayISO,
  parseDateISO,
  parseDecimalStr,
  parseOwnershipRatio,
} = require("./errors");
const { readReportFxMeta, getEffectiveRates } = require("./fx");
const {
  ROOT_DIR,
  store,
  clearStoreData,
  persistAsync,
  applyRestorePayload,
  requireHousehold,
  requireAsset,
  requireLiability,
  requireAccount,
  checkExpectedRevision,
} = require("./store");
const {
  requireWriteAuth,
  authStatusFor,
  getSessionHandler,
  setupPasscodeHandler,
  loginPasscodeHandler,
  logoutPasscodeHandler,
  isLoopbackRequest,
  hasPasscodeConfigured,
} = require("./auth");
const { latestValuation, computeBalanceSheet } = require("./wealth");
const { previewImportHandler, commitImportHandler } = require("./imports");

const PUBLIC_DIR = path.join(ROOT_DIR, "public");
const DOCS_DIR = path.join(ROOT_DIR, "docs");

function resolveAssetPath(name) {
  const inPublic = path.join(PUBLIC_DIR, name);
  if (fs.existsSync(inPublic)) return inPublic;
  // Static-data fallback when running cleanly before initial build copy
  if (["market.js", "sandbox.js", "report.json", "data.js"].includes(name)) {
    const inDocs = path.join(DOCS_DIR, name);
    if (fs.existsSync(inDocs)) return inDocs;
  }
  return null;
}

function v1Wrap(requireWrite, handler) {
  return async (req, res) => {
    try {
      if (requireWrite) requireWriteAuth(req);
      const result = await handler(req, res);
      if (result && result.__raw) {
        for (const [k, v] of Object.entries(result.headers || {})) {
          res.setHeader(k, v);
        }
        return res.status(result.status || 200).send(result.body);
      }
      return res.json({ ok: true, ...result });
    } catch (err) {
      if (err instanceof ApiError) {
        return res.status(err.status).json({
          ok: false,
          error: { code: err.code, message: err.message },
        });
      }
      return res.status(500).json({
        ok: false,
        error: {
          code: "internal_error",
          message: String(err && err.message ? err.message : err),
        },
      });
    }
  };
}

function registerRoutes(app) {
  let cachedMarket = null;
  let cachedSandbox = null;

  function getMarket() {
    if (cachedMarket) return cachedMarket;
    const p = resolveAssetPath("market.js");
    if (!p) return null;
    const txt = fs.readFileSync(p, "utf-8");
    const json = txt.slice(txt.indexOf("{"), txt.lastIndexOf("}") + 1);
    cachedMarket = JSON.parse(json);
    return cachedMarket;
  }

  function getSandbox() {
    if (cachedSandbox) return cachedSandbox;
    const p = resolveAssetPath("sandbox.js");
    if (!p) return null;
    cachedSandbox = require(p);
    return cachedSandbox;
  }

  function getReportBuffer() {
    const p = resolveAssetPath("report.json");
    if (!p) return null;
    return fs.readFileSync(p);
  }

  function getBundleGeneratedAt() {
    try {
      const buf = getReportBuffer();
      if (!buf) return null;
      const parsed = JSON.parse(buf.toString("utf-8"));
      return parsed.generated_at || null;
    } catch {
      return null;
    }
  }

  // ---------------------------------------------------------------------------
  // Backtest & Sandbox API routes
  // ---------------------------------------------------------------------------
  app.get("/healthz", (_req, res) => {
    res.json({ ok: true, ts: Date.now() / 1000 });
  });

  app.get("/api/report", (_req, res) => {
    const buf = getReportBuffer();
    if (!buf) {
      return res.status(503).json({ error: "report not built" });
    }
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    res.setHeader("Cache-Control", "no-store");
    return res.send(buf);
  });

  app.get("/api/universe", (req, res) => {
    const win = String(req.query.window || "A");
    const market = getMarket();
    const sandbox = getSandbox();
    if (!market || !sandbox) {
      return res.status(503).json({ error: "market data or sandbox engine unavailable" });
    }
    const rows = sandbox.universeAvailability(market, win);
    return res.json({ window: win, universe: rows });
  });

  function handleSandbox(req, res) {
    const body = req.body && typeof req.body === "object" ? req.body : {};
    const weights = body.weights || {};
    if (!weights || typeof weights !== "object" || Array.isArray(weights)) {
      return res.status(400).json({ error: "weights must be an object" });
    }
    const market = getMarket();
    const sandbox = getSandbox();
    if (!market || !sandbox) {
      return res.status(503).json({ error: "market data or sandbox engine unavailable" });
    }
    try {
      const result = sandbox.analyzeWeights(market, weights, {
        window: body.window || "A",
        rebal: body.rebal || "monthly",
        cash0: Number(body.cash0) || 1_000_000,
        splitRatio: Number(body.split_ratio) || 0.7,
        cashApy: Number(body.cash_apy) || 0,
      });
      return res.json(result);
    } catch (err) {
      return res.status(500).json({ error: String(err && err.message ? err.message : err) });
    }
  }

  app.post("/api/sandbox", handleSandbox);
  app.get("/api/sandbox", handleSandbox);

  app.all("/api/rebuild", (_req, res) => {
    cachedMarket = null;
    cachedSandbox = null;
    res.json({
      status: "reloaded",
      mode: "static_bundle",
      cache_reloaded: true,
      bundle_generated_at: getBundleGeneratedAt(),
      note: "已重载本地静态行情包与沙盒缓存（在线更新上游行情需运行 Python 数据管线）",
    });
  });

  // ---------------------------------------------------------------------------
  // Health, Auth & FX
  // ---------------------------------------------------------------------------
  app.get(
    "/api/v1/health",
    v1Wrap(false, () => ({
      version: "1.2.0",
      api_version: "v1",
      runtime: "node-static-bundle",
      revision: store.revision,
      server_time: Date.now() / 1000,
    })),
  );

  app.get("/api/v1/session", v1Wrap(false, (req) => getSessionHandler(req)));
  app.get("/api/v1/auth/status", v1Wrap(false, (req) => authStatusFor(req)));
  app.post("/api/v1/auth/setup", v1Wrap(false, setupPasscodeHandler));
  app.post("/api/v1/auth/login", v1Wrap(false, loginPasscodeHandler));
  app.post("/api/v1/auth/logout", v1Wrap(false, logoutPasscodeHandler));

  app.get(
    "/api/v1/fx",
    v1Wrap(false, () => {
      const meta = readReportFxMeta(ROOT_DIR);
      return {
        base_currency: "CNY",
        rates: getEffectiveRates(store),
        fx_as_of: meta.as_of,
        fx_source: meta.source,
      };
    }),
  );

  app.put(
    "/api/v1/fx",
    v1Wrap(true, async (req) => {
      const body = req.body || {};
      const rates = body.rates;
      if (!rates || typeof rates !== "object" || Array.isArray(rates)) {
        throw new ApiError(400, "invalid_request", "rates must be an object");
      }
      const next = { ...store.fxOverrides };
      for (const [ccy, val] of Object.entries(rates)) {
        const code = String(ccy || "").trim().toUpperCase();
        if (!code || code === "CNY" || code === "RMB") continue;
        if (val == null || val === "") {
          delete next[code];
          continue;
        }
        const num = Number(val);
        if (!Number.isFinite(num) || num <= 0) {
          throw new ApiError(400, "invalid_request", `Invalid FX rate for ${code}`);
        }
        next[code] = num;
      }
      store.fxOverrides = next;
      await persistAsync();
      return { rates: getEffectiveRates(store) };
    }),
  );

  // ---------------------------------------------------------------------------
  // Households & Accounts
  // ---------------------------------------------------------------------------
  app.get(
    "/api/v1/households",
    v1Wrap(false, () => ({
      households: Array.from(store.households.values()),
      revision: store.revision,
    })),
  );

  app.post(
    "/api/v1/households",
    v1Wrap(true, async (req) => {
      const body = req.body || {};
      checkExpectedRevision(body.expected_revision);
      const name = typeof body.name === "string" ? body.name.trim() : "";
      if (!name) throw new ApiError(400, "invalid_request", "Missing field: name");
      const currency =
        (typeof body.base_currency === "string" && body.base_currency.trim().toUpperCase()) ||
        "CNY";
      const household = {
        id: newId("hh"),
        name,
        base_currency: currency,
        created_at: new Date().toISOString(),
      };
      store.households.set(household.id, household);
      await persistAsync();
      return { household, revision: store.revision };
    }),
  );

  app.get(
    "/api/v1/accounts",
    v1Wrap(false, (req) => {
      const hhId = String(req.query.household_id || "").trim();
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing query param: household_id");
      requireHousehold(hhId);
      const accounts = Array.from(store.accounts.values()).filter(
        (a) => a.household_id === hhId,
      );
      return { accounts };
    }),
  );

  app.post(
    "/api/v1/accounts",
    v1Wrap(true, async (req) => {
      const body = req.body || {};
      checkExpectedRevision(body.expected_revision);
      const hhId = String(body.household_id || "").trim();
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing field: household_id");
      const hh = requireHousehold(hhId);
      const name = typeof body.name === "string" ? body.name.trim() : "";
      const type = typeof body.type === "string" ? body.type.trim() : "brokerage";
      if (!name) throw new ApiError(400, "invalid_request", "Missing field: name");
      const currency =
        (typeof body.currency === "string" && body.currency.trim().toUpperCase()) ||
        hh.base_currency;
      const account = {
        id: newId("acct"),
        household_id: hhId,
        name,
        type,
        currency,
        institution: body.institution ? String(body.institution).trim() : null,
        owner_ratio: "1",
      };
      store.accounts.set(account.id, account);
      await persistAsync();
      return { account, revision: store.revision };
    }),
  );

  app.delete(
    "/api/v1/accounts/:id",
    v1Wrap(true, async (req) => {
      const acct = requireAccount(req.params.id);
      store.accounts.delete(acct.id);
      // Detach assets pointing to the deleted account cleanly
      for (const a of store.assets.values()) {
        if (a.account_id === acct.id) {
          store.assets.set(a.id, { ...a, account_id: null });
        }
      }
      await persistAsync();
      return { deleted: acct.id, revision: store.revision };
    }),
  );

  // ---------------------------------------------------------------------------
  // Assets & Valuations (Full CRUD)
  // ---------------------------------------------------------------------------
  app.get(
    "/api/v1/assets",
    v1Wrap(false, (req) => {
      const hhId = String(req.query.household_id || "").trim();
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing query param: household_id");
      requireHousehold(hhId);
      const assets = Array.from(store.assets.values())
        .filter((a) => a.household_id === hhId)
        .map((a) => ({ ...a, valuation: latestValuation(a.id) }));
      return { assets, revision: store.revision };
    }),
  );

  app.post(
    "/api/v1/assets",
    v1Wrap(true, async (req) => {
      const body = req.body || {};
      checkExpectedRevision(body.expected_revision);
      const hhId = String(body.household_id || "").trim();
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing field: household_id");
      const hh = requireHousehold(hhId);
      const name = typeof body.name === "string" ? body.name.trim() : "";
      const assetType = typeof body.asset_type === "string" ? body.asset_type.trim() : "";
      if (!name) throw new ApiError(400, "invalid_request", "Missing field: name");
      if (!assetType) throw new ApiError(400, "invalid_request", "Missing field: asset_type");
      const ratioStr = parseOwnershipRatio(body.ownership_ratio, true);
      const currency =
        (typeof body.currency === "string" && body.currency.trim().toUpperCase()) ||
        hh.base_currency;
      const symbol =
        typeof body.symbol === "string" && body.symbol.trim() ? body.symbol.trim() : null;
      const acctId = body.account_id ? String(body.account_id).trim() : null;
      if (acctId) requireAccount(acctId);

      const asset = {
        id: newId("ast"),
        household_id: hhId,
        name,
        symbol,
        asset_type: ASSET_TYPE_ALIASES[assetType.toLowerCase()] || assetType,
        currency,
        ownership_ratio: ratioStr,
        status: "active",
        account_id: acctId,
      };
      store.assets.set(asset.id, asset);
      await persistAsync();
      return { asset: { ...asset, valuation: null }, revision: store.revision };
    }),
  );

  app.patch(
    "/api/v1/assets/:id",
    v1Wrap(true, async (req) => {
      const existing = requireAsset(req.params.id);
      const body = req.body || {};
      checkExpectedRevision(body.expected_revision);

      const next = { ...existing };
      if (body.name !== undefined) {
        const name = typeof body.name === "string" ? body.name.trim() : "";
        if (!name) throw new ApiError(400, "invalid_request", "Asset name cannot be empty");
        next.name = name;
      }
      if (body.symbol !== undefined) {
        next.symbol =
          typeof body.symbol === "string" && body.symbol.trim() ? body.symbol.trim() : null;
      }
      if (body.asset_type !== undefined) {
        const at = String(body.asset_type || "").trim();
        if (!at) throw new ApiError(400, "invalid_request", "asset_type cannot be empty");
        next.asset_type = ASSET_TYPE_ALIASES[at.toLowerCase()] || at;
      }
      if (body.currency !== undefined) {
        const ccy = String(body.currency || "").trim().toUpperCase();
        if (!ccy) throw new ApiError(400, "invalid_request", "currency cannot be empty");
        next.currency = ccy;
      }
      if (body.ownership_ratio !== undefined) {
        next.ownership_ratio = parseOwnershipRatio(body.ownership_ratio, true);
      }
      if (body.account_id !== undefined) {
        const acctId = body.account_id ? String(body.account_id).trim() : null;
        if (acctId) requireAccount(acctId);
        next.account_id = acctId;
      }
      if (body.status !== undefined) {
        const st = String(body.status || "").trim().toLowerCase();
        if (!["active", "closed", "frozen"].includes(st)) {
          throw new ApiError(400, "invalid_request", "Invalid asset status");
        }
        next.status = st;
      }

      store.assets.set(next.id, next);
      await persistAsync();
      return {
        asset: { ...next, valuation: latestValuation(next.id) },
        revision: store.revision,
      };
    }),
  );

  app.delete(
    "/api/v1/assets/:id",
    v1Wrap(true, async (req) => {
      const existing = requireAsset(req.params.id);
      store.assets.delete(existing.id);
      store.valuations.delete(existing.id);
      await persistAsync();
      return { deleted: existing.id, revision: store.revision };
    }),
  );

  app.get(
    "/api/v1/assets/:asset_id/valuations",
    v1Wrap(false, (req) => {
      const asset = requireAsset(req.params.asset_id);
      const valuations = store.valuations.get(asset.id) || [];
      return { valuations };
    }),
  );

  app.post(
    "/api/v1/assets/:asset_id/valuations",
    v1Wrap(true, async (req) => {
      const asset = requireAsset(req.params.asset_id);
      const body = req.body || {};
      checkExpectedRevision(body.expected_revision);
      const valDate = parseDateISO(body.valuation_date, "valuation_date");
      if (!valDate) throw new ApiError(400, "invalid_request", "Missing field: valuation_date");
      const amount = parseDecimalStr(body.amount, "amount");
      const valuation = {
        id: newId("val"),
        asset_id: asset.id,
        valuation_date: valDate,
        amount,
        method: (typeof body.method === "string" && body.method.trim()) || "MANUAL",
        quality_status: "OK",
        recorded_at: new Date().toISOString(),
        source_id: body.source_id ? String(body.source_id).trim() : null,
      };
      const list = store.valuations.get(asset.id) || [];
      list.push(valuation);
      store.valuations.set(asset.id, list);
      await persistAsync();
      return { valuation, revision: store.revision };
    }),
  );

  app.delete(
    "/api/v1/assets/:asset_id/valuations/:val_id",
    v1Wrap(true, async (req) => {
      const asset = requireAsset(req.params.asset_id);
      const list = store.valuations.get(asset.id) || [];
      const idx = list.findIndex((v) => v.id === req.params.val_id);
      if (idx === -1) {
        throw new ApiError(404, "not_found", `Valuation not found: ${req.params.val_id}`);
      }
      const [removed] = list.splice(idx, 1);
      store.valuations.set(asset.id, list);
      await persistAsync();
      return { deleted: removed.id, revision: store.revision };
    }),
  );

  // ---------------------------------------------------------------------------
  // Liabilities (Full CRUD + joint ownership ratio (0, 1])
  // ---------------------------------------------------------------------------
  app.get(
    "/api/v1/liabilities",
    v1Wrap(false, (req) => {
      const hhId = String(req.query.household_id || "").trim();
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing query param: household_id");
      requireHousehold(hhId);
      const liabilities = Array.from(store.liabilities.values()).filter(
        (l) => l.household_id === hhId,
      );
      return { liabilities, revision: store.revision };
    }),
  );

  app.post(
    "/api/v1/liabilities",
    v1Wrap(true, async (req) => {
      const body = req.body || {};
      checkExpectedRevision(body.expected_revision);
      const hhId = String(body.household_id || "").trim();
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing field: household_id");
      const hh = requireHousehold(hhId);
      const name = typeof body.name === "string" ? body.name.trim() : "";
      if (!name) throw new ApiError(400, "invalid_request", "Missing field: name");
      const outstanding = parseDecimalStr(body.outstanding_principal, "outstanding_principal");
      const original = parseDecimalStr(body.original_principal, "original_principal", false);
      const ratioStr = parseOwnershipRatio(body.ownership_ratio, false);
      const currency =
        (typeof body.currency === "string" && body.currency.trim().toUpperCase()) ||
        hh.base_currency;
      const liability = {
        id: newId("liab"),
        household_id: hhId,
        name,
        currency,
        outstanding_principal: outstanding,
        original_principal: original != null ? original : outstanding,
        ownership_ratio: ratioStr,
        status: "active",
        latest_snapshot: null,
      };
      store.liabilities.set(liability.id, liability);
      await persistAsync();
      return { liability, revision: store.revision };
    }),
  );

  app.patch(
    "/api/v1/liabilities/:id",
    v1Wrap(true, async (req) => {
      const existing = requireLiability(req.params.id);
      const body = req.body || {};
      checkExpectedRevision(body.expected_revision);
      const next = { ...existing };
      if (body.name !== undefined) {
        const name = typeof body.name === "string" ? body.name.trim() : "";
        if (!name) throw new ApiError(400, "invalid_request", "Liability name cannot be empty");
        next.name = name;
      }
      if (body.currency !== undefined) {
        const ccy = String(body.currency || "").trim().toUpperCase();
        if (!ccy) throw new ApiError(400, "invalid_request", "currency cannot be empty");
        next.currency = ccy;
      }
      if (body.outstanding_principal !== undefined) {
        next.outstanding_principal = parseDecimalStr(
          body.outstanding_principal,
          "outstanding_principal",
        );
      }
      if (body.original_principal !== undefined) {
        next.original_principal =
          parseDecimalStr(body.original_principal, "original_principal", false) ||
          next.outstanding_principal;
      }
      if (body.ownership_ratio !== undefined) {
        next.ownership_ratio = parseOwnershipRatio(body.ownership_ratio, false);
      }
      if (body.status !== undefined) {
        const st = String(body.status || "").trim().toLowerCase();
        if (!["active", "closed", "frozen"].includes(st)) {
          throw new ApiError(400, "invalid_request", "Invalid liability status");
        }
        next.status = st;
      }
      store.liabilities.set(next.id, next);
      await persistAsync();
      return { liability: next, revision: store.revision };
    }),
  );

  app.delete(
    "/api/v1/liabilities/:id",
    v1Wrap(true, async (req) => {
      const existing = requireLiability(req.params.id);
      store.liabilities.delete(existing.id);
      await persistAsync();
      return { deleted: existing.id, revision: store.revision };
    }),
  );

  // ---------------------------------------------------------------------------
  // Wealth Overview, Balance Sheet, Snapshots
  // ---------------------------------------------------------------------------
  app.get(
    "/api/v1/wealth/overview",
    v1Wrap(false, (req) => {
      const hhId = String(req.query.household_id || "").trim();
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing query param: household_id");
      const hh = requireHousehold(hhId);
      const asOf = parseDateISO(req.query.as_of, "as_of") || todayISO();
      const sheet = computeBalanceSheet(hh, asOf);
      return {
        as_of: sheet.as_of,
        base_currency: sheet.base_currency,
        total_assets: sheet.total_assets,
        total_liabilities: sheet.total_liabilities,
        net_worth: sheet.net_worth,
        unvalued: sheet.unvalued,
        data_revision: sheet.data_revision,
        store_revision: sheet.store_revision,
        cash_reconciliation: sheet.cash_reconciliation,
      };
    }),
  );

  app.get(
    "/api/v1/wealth/balance-sheet",
    v1Wrap(false, (req) => {
      const hhId = String(req.query.household_id || "").trim();
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing query param: household_id");
      const hh = requireHousehold(hhId);
      const asOf = parseDateISO(req.query.as_of, "as_of") || todayISO();
      return computeBalanceSheet(hh, asOf);
    }),
  );

  function getWealthSnapshots(req) {
    const hhId = String(req.query.household_id || "").trim();
    if (!hhId) throw new ApiError(400, "invalid_request", "Missing query param: household_id");
    requireHousehold(hhId);
    return { snapshots: store.snapshots.get(hhId) || [] };
  }

  app.get("/api/v1/wealth/history", v1Wrap(false, getWealthSnapshots));
  app.get("/api/v1/wealth/snapshots", v1Wrap(false, getWealthSnapshots));

  app.post(
    "/api/v1/wealth/snapshots",
    v1Wrap(true, async (req) => {
      const body = req.body || {};
      checkExpectedRevision(body.expected_revision);
      let hhId = "";
      let rawAsOf = body.as_of;
      if (body.household_id && typeof body.household_id === "object") {
        hhId = String(body.household_id.household_id || "").trim();
        rawAsOf = rawAsOf || body.household_id.as_of;
      } else {
        hhId = String(body.household_id || "").trim();
      }
      if (!hhId) throw new ApiError(400, "invalid_request", "Missing field: household_id");
      const hh = requireHousehold(hhId);
      const asOf = parseDateISO(rawAsOf, "as_of") || todayISO();
      const sheet = computeBalanceSheet(hh, asOf);
      const snapshot = {
        id: newId("snap"),
        household_id: hhId,
        as_of: asOf,
        data_revision: sheet.data_revision,
        calculation_version: "v1.1",
        net_worth: sheet.net_worth,
        total_assets: sheet.total_assets,
        total_liabilities: sheet.total_liabilities,
        created_at: new Date().toISOString(),
      };
      const list = store.snapshots.get(hhId) || [];
      list.push(snapshot);
      store.snapshots.set(hhId, list);
      await persistAsync();
      return { snapshot, revision: store.revision };
    }),
  );

  app.delete(
    "/api/v1/wealth/snapshots/:id",
    v1Wrap(true, async (req) => {
      const targetId = req.params.id;
      for (const [hhId, list] of store.snapshots.entries()) {
        const idx = list.findIndex((s) => s.id === targetId);
        if (idx !== -1) {
          list.splice(idx, 1);
          store.snapshots.set(hhId, list);
          await persistAsync();
          return { deleted: targetId, revision: store.revision };
        }
      }
      throw new ApiError(404, "not_found", `Snapshot not found: ${targetId}`);
    }),
  );

  // ---------------------------------------------------------------------------
  // Imports
  // ---------------------------------------------------------------------------
  app.post("/api/v1/imports/preview", v1Wrap(false, previewImportHandler));
  app.post("/api/v1/imports/commit", v1Wrap(true, commitImportHandler));
  app.get(
    "/api/v1/imports/:batch_id",
    v1Wrap(false, (req) => {
      const entry = store.importBatches.get(req.params.batch_id);
      if (!entry) {
        throw new ApiError(404, "not_found", `Import batch not found: ${req.params.batch_id}`);
      }
      return {
        batch: entry.batch,
        rows: entry.rows,
        errors: entry.errors,
      };
    }),
  );

  // ---------------------------------------------------------------------------
  // Market Data Status & Honest Static-Bundle Cache Reload
  // ---------------------------------------------------------------------------
  app.get(
    "/api/v1/market-data/status",
    v1Wrap(false, () => {
      const market = getMarket();
      const sandbox = getSandbox();
      const generatedAt = getBundleGeneratedAt();
      if (!market || !market.assets || !market.dates) {
        return { mode: "static_bundle", bundle_generated_at: generatedAt, rows: [] };
      }
      const dates = market.dates;
      const names = (sandbox && sandbox.NAME) || {};
      const rows = Object.keys(market.assets)
        .sort()
        .map((code) => {
          const arr = market.assets[code] || [];
          let count = 0;
          let lastDate = null;
          for (let i = 0; i < arr.length; i++) {
            if (arr[i] != null && arr[i] > 0) {
              count++;
              lastDate = dates[i] || lastDate;
            }
          }
          return {
            code,
            name: names[code] || code,
            last_date: lastDate,
            rows: count,
          };
        });
      return { mode: "static_bundle", bundle_generated_at: generatedAt, rows };
    }),
  );

  app.post(
    "/api/v1/market-data/refresh",
    v1Wrap(true, (req) => {
      const body = req.body || {};
      const codes = body.codes;
      if (!Array.isArray(codes) || codes.length === 0) {
        throw new ApiError(400, "invalid_request", "codes must be a non-empty array");
      }
      const cleaned = codes.map((c) => String(c || "").trim()).filter(Boolean);
      if (cleaned.length === 0) {
        throw new ApiError(400, "invalid_request", "codes must contain non-empty strings");
      }
      cachedMarket = null;
      const market = getMarket();
      const available =
        market && market.assets
          ? cleaned.filter((c) => Object.prototype.hasOwnProperty.call(market.assets, c))
          : [];
      return {
        started: false,
        cache_reloaded: true,
        mode: "static_bundle",
        bundle_generated_at: getBundleGeneratedAt(),
        codes: cleaned,
        reloaded: available,
      };
    }),
  );

  // ---------------------------------------------------------------------------
  // Backup export, restore, and safe clear
  // ---------------------------------------------------------------------------
  app.get(
    "/api/v1/backup/export",
    v1Wrap(false, (req) => {
      // Enforce auth on remote / passcode-protected deployments to protect private ledger export
      if (!isLoopbackRequest(req) || hasPasscodeConfigured()) {
        requireWriteAuth(req);
      }
      const hhId = req.query.household_id ? String(req.query.household_id).trim() : null;
      let households = Array.from(store.households.values());
      if (hhId) {
        requireHousehold(hhId);
        households = households.filter((h) => h.id === hhId);
      }
      const hhIds = new Set(households.map((h) => h.id));
      const accounts = Array.from(store.accounts.values()).filter((a) =>
        hhIds.has(a.household_id),
      );
      const assets = Array.from(store.assets.values()).filter((a) =>
        hhIds.has(a.household_id),
      );
      const valuations = [];
      for (const a of assets) {
        valuations.push(...(store.valuations.get(a.id) || []));
      }
      const liabilities = Array.from(store.liabilities.values()).filter((l) =>
        hhIds.has(l.household_id),
      );
      const transactions = [];
      const wealthSnapshots = [];
      for (const id of hhIds) {
        transactions.push(...(store.transactions.get(id) || []));
        for (const s of store.snapshots.get(id) || []) {
          wealthSnapshots.push(s.household_id ? s : { ...s, household_id: id });
        }
      }

      const payload = {
        exported_at: new Date().toISOString(),
        api_version: "v1",
        households,
        accounts,
        assets,
        valuations,
        liabilities,
        transactions,
        wealth_snapshots: wealthSnapshots,
      };
      const iso = new Date().toISOString();
      const stamp =
        iso.slice(0, 10).replace(/-/g, "") + "-" + iso.slice(11, 19).replace(/:/g, "");
      const filename = `vlab-backup-${stamp}.json`;
      return {
        __raw: true,
        status: 200,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "Content-Disposition": `attachment; filename="${filename}"`,
        },
        body: Buffer.from(JSON.stringify(payload, null, 2), "utf-8"),
      };
    }),
  );

  app.post(
    "/api/v1/backup/restore",
    v1Wrap(true, async (req) => {
      const body = req.body || {};
      const mode = body.mode === "replace" ? "replace" : "merge";
      const payload = body.payload && typeof body.payload === "object" ? body.payload : body;
      const restored = applyRestorePayload(payload, mode);
      await persistAsync();
      return { mode, restored, revision: store.revision };
    }),
  );

  app.post(
    "/api/v1/backup/clear",
    v1Wrap(true, async (req) => {
      const body = req.body || {};
      if (body.confirm !== "CLEAR") {
        throw new ApiError(400, "invalid_request", "Confirmation string 'CLEAR' is required");
      }
      clearStoreData();
      await persistAsync();
      return { cleared: true, revision: store.revision };
    }),
  );

  // ---------------------------------------------------------------------------
  // Static frontend (public/ primary)
  // ---------------------------------------------------------------------------
  app.use(express.static(PUBLIC_DIR, { maxAge: "5m" }));
  app.use((req, res, next) => {
    if (["/market.js", "/sandbox.js", "/report.json", "/data.js"].includes(req.path)) {
      const p = path.join(DOCS_DIR, path.basename(req.path));
      if (fs.existsSync(p)) return res.sendFile(p);
    }
    return next();
  });

  app.get("*", (_req, res) => {
    const idx = path.join(PUBLIC_DIR, "index.html");
    if (!fs.existsSync(idx)) return res.status(404).send("index.html not found");
    return res.sendFile(idx);
  });
}

module.exports = { registerRoutes };
