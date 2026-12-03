const fs = require("node:fs");
const fsp = require("node:fs/promises");
const path = require("node:path");
const { ApiError } = require("./errors");

const ROOT_DIR = path.resolve(__dirname, "..");
const DATA_DIR = path.resolve(ROOT_DIR, "data");
const rawLedgerName = (process.env.VLAB_LEDGER_FILE || "ledger.json").trim();
const safeLedgerName =
  path.basename(rawLedgerName).replace(/[^a-zA-Z0-9._-]/g, "") || "ledger.json";
const LEDGER_FILE = path.resolve(DATA_DIR, safeLedgerName);
if (!LEDGER_FILE.startsWith(DATA_DIR + path.sep)) {
  throw new Error("Invalid ledger storage path");
}

const store = {
  households: new Map(), // id -> household
  accounts: new Map(), // id -> account
  assets: new Map(), // id -> asset
  valuations: new Map(), // asset_id -> Valuation[]
  liabilities: new Map(), // id -> liability
  transactions: new Map(), // household_id -> tx[]
  snapshots: new Map(), // household_id -> snapshot[]
  importBatches: new Map(), // batch_id -> { batch, rows, errors }
  fxOverrides: {}, // ISO -> CNY rate overrides
  auth: {
    passcodeSalt: null,
    passcodeHash: null,
  },
  revision: 0,
};

function clearStoreData() {
  store.households.clear();
  store.accounts.clear();
  store.assets.clear();
  store.valuations.clear();
  store.liabilities.clear();
  store.transactions.clear();
  store.snapshots.clear();
  store.importBatches.clear();
  store.fxOverrides = {};
  store.revision += 1;
}

function serializeStorePayload(includeAuth = true) {
  const households = Array.from(store.households.values());
  const accounts = Array.from(store.accounts.values());
  const assets = Array.from(store.assets.values());
  const valuations = [];
  for (const list of store.valuations.values()) {
    valuations.push(...list);
  }
  const liabilities = Array.from(store.liabilities.values());
  const transactions = [];
  for (const list of store.transactions.values()) {
    transactions.push(...list);
  }
  const wealthSnapshots = [];
  for (const [hhId, list] of store.snapshots.entries()) {
    for (const s of list) {
      wealthSnapshots.push(s.household_id ? s : { ...s, household_id: hhId });
    }
  }
  const base = {
    schema_version: 2,
    revision: store.revision,
    saved_at: new Date().toISOString(),
    households,
    accounts,
    assets,
    valuations,
    liabilities,
    transactions,
    wealth_snapshots: wealthSnapshots,
    fx_overrides: { ...store.fxOverrides },
  };
  if (includeAuth && store.auth && store.auth.passcodeHash && store.auth.passcodeSalt) {
    base.auth = {
      passcodeSalt: store.auth.passcodeSalt,
      passcodeHash: store.auth.passcodeHash,
    };
  }
  return base;
}

// Async serialized atomic write queue (non-blocking event loop, safe ordering)
let writeChain = Promise.resolve();
let queuedWriteCounter = 0;

function persistAsync() {
  store.revision += 1;
  const ticket = ++queuedWriteCounter;
  const payload = JSON.stringify(serializeStorePayload(true), null, 2);

  const run = async () => {
    // Coalesce intermediate queued snapshots if a newer write already serialized fresh state,
    // while still honoring awaited callers cleanly.
    if (ticket < queuedWriteCounter) return;
    await fsp.mkdir(DATA_DIR, { recursive: true });
    const tmpFile = `${LEDGER_FILE}.${process.pid}.tmp`;
    await fsp.writeFile(tmpFile, payload, "utf-8");
    await fsp.rename(tmpFile, LEDGER_FILE);
  };

  writeChain = writeChain.then(run, run);
  return writeChain;
}

function saveLedgerToDisk() {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  const tmpFile = `${LEDGER_FILE}.tmp`;
  const payload = JSON.stringify(serializeStorePayload(true), null, 2);
  fs.writeFileSync(tmpFile, payload, "utf-8");
  fs.renameSync(tmpFile, LEDGER_FILE);
}

function flushSaves() {
  return writeChain;
}

function applyRestorePayload(raw, mode = "merge", options = {}) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new ApiError(400, "invalid_request", "Backup payload must be a JSON object");
  }
  const listFields = [
    "households",
    "accounts",
    "assets",
    "valuations",
    "liabilities",
    "transactions",
    "wealth_snapshots",
  ];
  for (const key of listFields) {
    if (raw[key] != null && !Array.isArray(raw[key])) {
      throw new ApiError(400, "invalid_request", `Field '${key}' must be an array`);
    }
  }
  const households = raw.households || [];
  const accounts = raw.accounts || [];
  const assets = raw.assets || [];
  const valuations = raw.valuations || [];
  const liabilities = raw.liabilities || [];
  const transactions = raw.transactions || [];
  const snapshots = raw.wealth_snapshots || [];

  for (const h of households) {
    if (!h || typeof h !== "object" || typeof h.id !== "string" || !h.id.trim() || typeof h.name !== "string") {
      throw new ApiError(400, "invalid_request", "Each household must include string id and name");
    }
  }
  for (const a of accounts) {
    if (!a || typeof a !== "object" || typeof a.id !== "string" || typeof a.household_id !== "string") {
      throw new ApiError(400, "invalid_request", "Each account must include id and household_id");
    }
  }
  for (const a of assets) {
    if (!a || typeof a !== "object" || typeof a.id !== "string" || typeof a.household_id !== "string") {
      throw new ApiError(400, "invalid_request", "Each asset must include id and household_id");
    }
  }
  for (const v of valuations) {
    if (!v || typeof v !== "object" || typeof v.id !== "string" || typeof v.asset_id !== "string") {
      throw new ApiError(400, "invalid_request", "Each valuation must include id and asset_id");
    }
  }
  for (const l of liabilities) {
    if (!l || typeof l !== "object" || typeof l.id !== "string" || typeof l.household_id !== "string") {
      throw new ApiError(400, "invalid_request", "Each liability must include id and household_id");
    }
  }
  for (const tx of transactions) {
    if (!tx || typeof tx !== "object" || typeof tx.id !== "string" || typeof tx.household_id !== "string") {
      throw new ApiError(400, "invalid_request", "Each transaction must include id and household_id");
    }
  }
  for (const s of snapshots) {
    if (!s || typeof s !== "object" || typeof s.id !== "string") {
      throw new ApiError(400, "invalid_request", "Each snapshot must include string id");
    }
  }

  if (mode === "replace") {
    clearStoreData();
  }

  for (const h of households) store.households.set(h.id, h);
  for (const a of accounts) store.accounts.set(a.id, a);
  for (const a of assets) store.assets.set(a.id, a);
  for (const l of liabilities) store.liabilities.set(l.id, l);

  for (const v of valuations) {
    const list = store.valuations.get(v.asset_id) || [];
    if (!list.some((x) => x.id === v.id)) list.push(v);
    store.valuations.set(v.asset_id, list);
  }
  for (const tx of transactions) {
    const list = store.transactions.get(tx.household_id) || [];
    if (!list.some((x) => x.id === tx.id)) list.push(tx);
    store.transactions.set(tx.household_id, list);
  }
  const fallbackHhId = households.length === 1 ? households[0].id : null;
  for (const s of snapshots) {
    const hhId = s.household_id || fallbackHhId;
    if (!hhId) continue;
    const list = store.snapshots.get(hhId) || [];
    if (!list.some((x) => x.id === s.id)) {
      list.push(s.household_id ? s : { ...s, household_id: hhId });
    }
    store.snapshots.set(hhId, list);
  }

  if (raw.fx_overrides && typeof raw.fx_overrides === "object") {
    for (const [k, v] of Object.entries(raw.fx_overrides)) {
      const code = String(k || "").trim().toUpperCase();
      const num = Number(v);
      if (code && Number.isFinite(num) && num > 0) {
        store.fxOverrides[code] = num;
      }
    }
  }

  if (options.loadAuth && raw.auth && raw.auth.passcodeHash && raw.auth.passcodeSalt) {
    store.auth = {
      passcodeSalt: String(raw.auth.passcodeSalt),
      passcodeHash: String(raw.auth.passcodeHash),
    };
  }
  if (typeof raw.revision === "number" && Number.isFinite(raw.revision)) {
    store.revision = Math.max(store.revision, raw.revision);
  }

  return {
    households: households.length,
    accounts: accounts.length,
    assets: assets.length,
    valuations: valuations.length,
    liabilities: liabilities.length,
    transactions: transactions.length,
    wealth_snapshots: snapshots.length,
  };
}

function loadLedgerFromDisk() {
  if (!fs.existsSync(LEDGER_FILE)) return;
  try {
    const txt = fs.readFileSync(LEDGER_FILE, "utf-8");
    if (!txt.trim()) return;
    const parsed = JSON.parse(txt);
    applyRestorePayload(parsed, "replace", { loadAuth: true });
  } catch (err) {
    console.warn("Failed to load persisted ledger.json:", err && err.message ? err.message : err);
  }
}

function requireHousehold(id) {
  const hh = store.households.get(id);
  if (!hh) throw new ApiError(404, "not_found", `Household not found: ${id}`);
  return hh;
}

function requireAsset(id) {
  const asset = store.assets.get(id);
  if (!asset) throw new ApiError(404, "not_found", `Asset not found: ${id}`);
  return asset;
}

function requireLiability(id) {
  const liab = store.liabilities.get(id);
  if (!liab) throw new ApiError(404, "not_found", `Liability not found: ${id}`);
  return liab;
}

function requireAccount(id) {
  const acct = store.accounts.get(id);
  if (!acct) throw new ApiError(404, "not_found", `Account not found: ${id}`);
  return acct;
}

function checkExpectedRevision(expectedRevision) {
  if (expectedRevision == null || expectedRevision === "") return;
  const num = Number(expectedRevision);
  if (!Number.isFinite(num)) {
    throw new ApiError(400, "invalid_request", "expected_revision must be numeric");
  }
  if (num !== store.revision) {
    throw new ApiError(
      409,
      "conflict",
      `Revision conflict: expected ${num}, current ${store.revision}`,
    );
  }
}

loadLedgerFromDisk();

module.exports = {
  ROOT_DIR,
  DATA_DIR,
  LEDGER_FILE,
  store,
  clearStoreData,
  serializeStorePayload,
  persistAsync,
  saveLedgerToDisk,
  flushSaves,
  applyRestorePayload,
  loadLedgerFromDisk,
  requireHousehold,
  requireAsset,
  requireLiability,
  requireAccount,
  checkExpectedRevision,
};
