const express = require("express");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const PORT = Number(process.env.PORT) || 3000;
const HOST = "0.0.0.0";
const PUBLIC_DIR = path.join(__dirname, "public");
const DOCS_DIR = path.join(__dirname, "docs");

const LOCAL_TOKEN =
  (process.env.VLAB_LOCAL_TOKEN || "").trim() ||
  crypto.randomBytes(24).toString("base64url");

// ---------------------------------------------------------------------------
// Load backtest report, market matrix, and pure-JS sandbox engine
// ---------------------------------------------------------------------------
function resolveAssetPath(name) {
  const inPublic = path.join(PUBLIC_DIR, name);
  if (fs.existsSync(inPublic)) return inPublic;
  const inDocs = path.join(DOCS_DIR, name);
  if (fs.existsSync(inDocs)) return inDocs;
  return null;
}

let cachedMarket = null;
function getMarket() {
  if (cachedMarket) return cachedMarket;
  const p = resolveAssetPath("market.js");
  if (!p) return null;
  const txt = fs.readFileSync(p, "utf-8");
  const json = txt.slice(txt.indexOf("{"), txt.lastIndexOf("}") + 1);
  cachedMarket = JSON.parse(json);
  return cachedMarket;
}

let cachedSandbox = null;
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

// ---------------------------------------------------------------------------
// Local-first persistent ledger & wealth store (atomic JSON persistence)
// ---------------------------------------------------------------------------
const DATA_DIR = path.resolve(__dirname, "data");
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
  importBatches: new Map(), // batch_id -> { batch, rows }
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
}

function serializeStorePayload() {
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
  return {
    schema_version: 1,
    saved_at: new Date().toISOString(),
    households,
    accounts,
    assets,
    valuations,
    liabilities,
    transactions,
    wealth_snapshots: wealthSnapshots,
  };
}

function saveLedgerToDisk() {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  const tmpFile = `${LEDGER_FILE}.tmp`;
  const payload = JSON.stringify(serializeStorePayload(), null, 2);
  fs.writeFileSync(tmpFile, payload, "utf-8");
  fs.renameSync(tmpFile, LEDGER_FILE);
}

function applyRestorePayload(raw, mode = "merge") {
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
    applyRestorePayload(parsed, "replace");
  } catch (err) {
    console.warn("Failed to load persisted ledger.json:", err && err.message ? err.message : err);
  }
}

loadLedgerFromDisk();

function newId(prefix) {
  return `${prefix}_${crypto.randomBytes(6).toString("hex")}`;
}

function todayISO() {
  return new Date().toISOString().slice(0, 10);
}

function parseDateISO(value, field) {
  if (value == null || value === "") return null;
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value.trim())) {
    throw new ApiError(400, "invalid_request", `${field} must be YYYY-MM-DD`);
  }
  const trimmed = value.trim();
  const d = new Date(trimmed + "T00:00:00Z");
  if (Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== trimmed) {
    throw new ApiError(400, "invalid_request", `${field} is not a valid calendar date`);
  }
  return trimmed;
}

function parseDecimalStr(value, field, required = true) {
  if (value == null || value === "") {
    if (required) throw new ApiError(400, "invalid_request", `Missing field: ${field}`);
    return null;
  }
  if (typeof value === "boolean") {
    throw new ApiError(400, "invalid_request", `${field} cannot be boolean`);
  }
  const s = String(value).trim();
  if (!/^[+-]?(\d+(\.\d+)?|\.\d+)$/.test(s)) {
    throw new ApiError(400, "invalid_request", `${field} is not a valid number: ${value}`);
  }
  const num = Number(s);
  if (!Number.isFinite(num)) {
    throw new ApiError(400, "invalid_request", `${field} is not finite`);
  }
  return s;
}

function formatMoneyNum(num) {
  const rounded = Math.round((num + Number.EPSILON) * 100) / 100;
  if (Object.is(rounded, -0)) return "0";
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(2);
}

// Reference FX rates against CNY for multi-currency household aggregation
const CNY_RATES = {
  CNY: 1,
  USD: 7.24,
  EUR: 7.85,
  HKD: 0.93,
  GBP: 9.18,
  JPY: 0.048,
};

function fxRate(fromCcy, toCcy) {
  const from = (fromCcy || "CNY").toUpperCase();
  const to = (toCcy || "CNY").toUpperCase();
  if (from === to) return 1;
  const rFrom = CNY_RATES[from];
  const rTo = CNY_RATES[to];
  if (!rFrom || !rTo) return null;
  return rFrom / rTo;
}

class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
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

function latestValuation(assetId, asOf = null) {
  const list = store.valuations.get(assetId) || [];
  const filtered = asOf ? list.filter((v) => v.valuation_date <= asOf) : list;
  if (!filtered.length) return null;
  const sorted = [...filtered].sort((a, b) => {
    if (a.valuation_date !== b.valuation_date) {
      return a.valuation_date < b.valuation_date ? -1 : 1;
    }
    return a.recorded_at < b.recorded_at ? -1 : a.recorded_at > b.recorded_at ? 1 : 0;
  });
  return sorted[sorted.length - 1];
}

function computeBalanceSheet(household, asOf) {
  const baseCcy = household.base_currency || "CNY";
  const hhAssets = Array.from(store.assets.values()).filter(
    (a) => a.household_id === household.id && a.status !== "closed",
  );
  const hhLiabs = Array.from(store.liabilities.values()).filter(
    (l) => l.household_id === household.id && l.status !== "closed",
  );

  let totalAssets = 0;
  let totalLiabilities = 0;
  const assetLines = [];
  const liabilityLines = [];
  const unvalued = [];
  const valuedCashByCcy = {};

  for (const a of hhAssets) {
    const val = latestValuation(a.id, asOf);
    if (!val) {
      unvalued.push({
        subject_type: "asset",
        subject_id: a.id,
        name: a.name,
        currency: a.currency,
        reason: "no_valuation",
      });
      continue;
    }
    const amt = Number(val.amount);
    const ratio = Number(a.ownership_ratio || "1");
    const rate = fxRate(a.currency, baseCcy);
    if (rate == null) {
      unvalued.push({
        subject_type: "asset",
        subject_id: a.id,
        name: a.name,
        currency: a.currency,
        reason: "missing_fx_rate",
      });
      continue;
    }
    const baseAmt = amt * ratio * rate;
    totalAssets += baseAmt;
    if (String(a.asset_type).toLowerCase() === "cash") {
      valuedCashByCcy[a.currency] = (valuedCashByCcy[a.currency] || 0) + amt * ratio;
    }
    assetLines.push({
      asset_id: a.id,
      name: a.name,
      currency: a.currency,
      amount: val.amount,
      base_amount: formatMoneyNum(baseAmt),
      fx_rate: String(rate),
      fx_rate_date: asOf,
      ownership_ratio: a.ownership_ratio,
      valuation_id: val.id,
      method: val.method,
    });
  }

  for (const l of hhLiabs) {
    const amt = Number(l.outstanding_principal);
    const rate = fxRate(l.currency, baseCcy);
    const baseAmt = rate == null ? amt : amt * rate;
    totalLiabilities += baseAmt;
    liabilityLines.push({
      liability_id: l.id,
      name: l.name,
      currency: l.currency,
      amount: l.outstanding_principal,
      base_amount: formatMoneyNum(baseAmt),
      ownership_ratio: "1",
    });
  }

  // Reconcile cash transactions vs cash valuations
  const txs = (store.transactions.get(household.id) || []).filter(
    (t) => t.date <= asOf,
  );
  const txCashByCcy = {};
  for (const tx of txs) {
    const ccy = (tx.currency || baseCcy).toUpperCase();
    const amt = Number(tx.amount || 0);
    if (!Number.isFinite(amt)) continue;
    const tp = String(tx.type || "").toLowerCase();
    if (tp === "deposit" || tp === "sell" || tp === "dividend" || tp === "interest") {
      txCashByCcy[ccy] = (txCashByCcy[ccy] || 0) + amt;
    } else if (tp === "withdraw" || tp === "buy" || tp === "fee") {
      txCashByCcy[ccy] = (txCashByCcy[ccy] || 0) - amt;
    }
  }

  const allCashCcys = new Set([
    ...Object.keys(valuedCashByCcy),
    ...Object.keys(txCashByCcy),
  ]);
  const fromTransactions = {};
  const valuedAssets = {};
  const differences = {};
  for (const ccy of allCashCcys) {
    const tv = txCashByCcy[ccy];
    const av = valuedCashByCcy[ccy];
    if (tv != null) fromTransactions[ccy] = formatMoneyNum(tv);
    if (av != null) valuedAssets[ccy] = formatMoneyNum(av);
    const diff = (av || 0) - (tv || 0);
    if (Math.abs(diff) > 0.005) {
      differences[ccy] = formatMoneyNum(diff);
    }
  }

  const netWorth = totalAssets - totalLiabilities;
  const revInput = JSON.stringify({
    household_id: household.id,
    as_of: asOf,
    assetLines,
    liabilityLines,
    unvalued,
  });
  const dataRevision = crypto
    .createHash("sha256")
    .update(revInput)
    .digest("hex")
    .slice(0, 12);

  return {
    as_of: asOf,
    as_of_date: asOf,
    base_currency: baseCcy,
    total_assets: formatMoneyNum(totalAssets),
    total_liabilities: formatMoneyNum(totalLiabilities),
    net_worth: formatMoneyNum(netWorth),
    assets: assetLines,
    liabilities: liabilityLines,
    unvalued,
    linked_liabilities: {},
    data_revision: dataRevision,
    cash_reconciliation: {
      from_transactions: fromTransactions,
      valued_assets: valuedAssets,
      differences,
    },
  };
}

// ---------------------------------------------------------------------------
// Import template detection & validation
// ---------------------------------------------------------------------------
const IMPORT_TEMPLATES = {
  transaction: {
    fields: [
      "date",
      "type",
      "symbol",
      "name",
      "quantity",
      "price",
      "amount",
      "fee",
      "currency",
      "account",
      "reference",
      "notes",
    ],
    aliases: {
      date: ["date", "trade_date", "transaction_date", "日期", "交易日期", "成交日期", "time"],
      type: ["type", "side", "action", "operation", "类型", "交易类型", "方向"],
      symbol: ["symbol", "code", "ticker", "代码", "证券代码", "股票代码"],
      name: ["name", "asset_name", "名称", "证券名称", "资产名称"],
      quantity: ["quantity", "qty", "shares", "volume", "数量", "股数", "份额"],
      price: ["price", "unit_price", "单价", "成交价", "价格"],
      amount: ["amount", "value", "total", "turnover", "金额", "成交金额", "发生额"],
      fee: ["fee", "commission", "手续费", "费用", "佣金", "税费"],
      currency: ["currency", "ccy", "币种", "货币", "单位"],
      account: ["account", "account_name", "account_id", "账户", "账户名", "开户行"],
      reference: ["reference", "external_reference", "id", "order_id", "流水号", "交易编号"],
      notes: ["notes", "note", "memo", "remark", "comment", "备注", "说明"],
    },
  },
  asset: {
    fields: ["name", "type", "symbol", "currency", "category", "account", "quantity", "cost", "notes"],
    aliases: {
      name: ["name", "asset_name", "名称", "资产名称"],
      type: ["type", "asset_type", "类别", "类型", "资产类型"],
      symbol: ["symbol", "code", "ticker", "代码", "证券代码"],
      currency: ["currency", "ccy", "币种", "货币", "单位"],
      category: ["category", "asset_class", "分类", "大类"],
      account: ["account", "account_name", "account_id", "账户", "账户名", "开户行"],
      quantity: ["quantity", "qty", "shares", "数量", "份额", "持仓"],
      cost: ["cost", "cost_basis", "avg_cost", "unit_cost", "成本", "成本价", "持仓成本"],
      notes: ["notes", "note", "memo", "remark", "comment", "备注", "说明"],
    },
  },
  valuation: {
    fields: ["name", "symbol", "date", "amount", "currency", "method", "source", "notes"],
    aliases: {
      name: ["name", "asset_name", "名称", "资产名称"],
      symbol: ["symbol", "code", "ticker", "代码", "证券代码"],
      date: ["date", "valuation_date", "as_of", "日期", "估值日期", "估值日"],
      amount: ["amount", "value", "market_value", "金额", "估值", "市值"],
      currency: ["currency", "ccy", "币种", "货币", "单位"],
      method: ["method", "valuation_method", "估值方式", "方式"],
      source: ["source", "data_source", "来源"],
      notes: ["notes", "note", "memo", "remark", "comment", "备注", "说明"],
    },
  },
};

const ASSET_TYPE_ALIASES = {
  cash: "cash",
  现金: "cash",
  存款: "cash",
  stock: "stock",
  股票: "stock",
  equity: "stock",
  fund: "fund",
  基金: "fund",
  etf: "fund",
  bond: "bond",
  债券: "bond",
  metal: "metal",
  贵金属: "metal",
  gold: "metal",
  property: "property",
  房产: "property",
  real_estate: "property",
  other: "other",
  其他: "other",
};

function detectColumns(headers, importType) {
  const tpl = IMPORT_TEMPLATES[importType];
  if (!tpl) {
    throw new ApiError(422, "invalid_request", `Unknown import_type: ${importType}`);
  }
  const lowered = new Map();
  for (const h of headers) {
    lowered.set(String(h).trim().toLowerCase(), h);
  }
  const mapping = {};
  for (const field of tpl.fields) {
    const candidates = [field, ...(tpl.aliases[field] || [])];
    for (const c of candidates) {
      const hit = lowered.get(c.toLowerCase());
      if (hit !== undefined) {
        mapping[field] = hit;
        break;
      }
    }
  }
  return mapping;
}

function parseCsvText(text) {
  const lines = String(text || "")
    .replace(/^\uFEFF/, "")
    .split(/\r?\n/)
    .filter((l) => l.trim().length > 0);
  if (!lines.length) throw new ApiError(400, "invalid_request", "CSV is empty");
  const parseLine = (line) => {
    const cells = [];
    let cur = "";
    let quoted = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (quoted) {
        if (ch === '"' && line[i + 1] === '"') {
          cur += '"';
          i++;
        } else if (ch === '"') {
          quoted = false;
        } else {
          cur += ch;
        }
      } else if (ch === '"') {
        quoted = true;
      } else if (ch === ",") {
        cells.push(cur);
        cur = "";
      } else {
        cur += ch;
      }
    }
    cells.push(cur);
    return cells;
  };
  const headers = parseLine(lines[0]).map((h) => h.trim());
  const rows = lines.slice(1).map((line) => {
    const vals = parseLine(line);
    const obj = {};
    headers.forEach((h, idx) => {
      obj[h] = vals[idx] != null ? vals[idx] : "";
    });
    return obj;
  });
  return { headers, rows };
}

// ---------------------------------------------------------------------------
// Express app setup
// ---------------------------------------------------------------------------
const app = express();
app.use(express.json({ limit: "4mb" }));
app.use(express.text({ type: ["text/csv", "text/plain"], limit: "4mb" }));

// Same-origin CORS check matching original server.py behavior
app.use((req, res, next) => {
  const origin = req.headers.origin;
  const host = (req.headers.host || "").toLowerCase();
  if (origin && origin !== "null") {
    try {
      const netloc = new URL(origin).host.toLowerCase();
      if (netloc && netloc === host) {
        res.setHeader("Access-Control-Allow-Origin", origin);
        res.setHeader("Vary", "Origin");
      }
    } catch {
      // ignore malformed origin
    }
  }
  next();
});

// ---------------------------------------------------------------------------
// Legacy / Backtest Dashboard API routes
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
  res.send(buf);
});

app.get("/api/universe", (req, res) => {
  const win = String(req.query.window || "A");
  const market = getMarket();
  const sandbox = getSandbox();
  if (!market || !sandbox) {
    return res.status(503).json({ error: "market data or sandbox engine unavailable" });
  }
  const rows = sandbox.universeAvailability(market, win);
  res.json({ window: win, universe: rows });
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
    res.json(result);
  } catch (err) {
    res.status(500).json({ error: String(err && err.message ? err.message : err) });
  }
}

app.post("/api/sandbox", handleSandbox);
app.get("/api/sandbox", handleSandbox);

app.all("/api/rebuild", (_req, res) => {
  cachedMarket = null;
  cachedSandbox = null;
  res.json({
    status: "reloaded",
    note: "已刷新本地行情矩阵与沙盒引擎缓存",
  });
});

// ---------------------------------------------------------------------------
// /api/v1/* Ledger & Wealth API routes
// ---------------------------------------------------------------------------
function checkToken(req) {
  const provided = req.get("X-VLAB-Token") || "";
  if (!provided || provided !== LOCAL_TOKEN) {
    throw new ApiError(401, "unauthorized", "Write requests require X-VLAB-Token");
  }
}

function v1Wrap(requireWrite, handler) {
  return (req, res) => {
    try {
      if (requireWrite) checkToken(req);
      const result = handler(req, res);
      if (result && result.__raw) {
        for (const [k, v] of Object.entries(result.headers || {})) {
          res.setHeader(k, v);
        }
        return res.status(result.status || 200).send(result.body);
      }
      res.json({ ok: true, ...result });
    } catch (err) {
      if (err instanceof ApiError) {
        return res.status(err.status).json({
          ok: false,
          error: { code: err.code, message: err.message },
        });
      }
      res.status(500).json({
        ok: false,
        error: { code: "internal_error", message: String(err && err.message ? err.message : err) },
      });
    }
  };
}

app.get(
  "/api/v1/health",
  v1Wrap(false, () => ({
    version: "1.1.1",
    api_version: "v1",
    server_time: Date.now() / 1000,
  })),
);

app.get(
  "/api/v1/session",
  v1Wrap(false, () => ({
    token: LOCAL_TOKEN,
    write_protected: true,
  })),
);

app.get(
  "/api/v1/households",
  v1Wrap(false, () => ({
    households: Array.from(store.households.values()),
  })),
);

app.post(
  "/api/v1/households",
  v1Wrap(true, (req) => {
    const body = req.body || {};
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
    saveLedgerToDisk();
    return { household };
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
  v1Wrap(true, (req) => {
    const body = req.body || {};
    const hhId = String(body.household_id || "").trim();
    if (!hhId) throw new ApiError(400, "invalid_request", "Missing field: household_id");
    const hh = requireHousehold(hhId);
    const name = typeof body.name === "string" ? body.name.trim() : "";
    const type = typeof body.type === "string" ? body.type.trim() : "";
    if (!name) throw new ApiError(400, "invalid_request", "Missing field: name");
    if (!type) throw new ApiError(400, "invalid_request", "Missing field: type");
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
    saveLedgerToDisk();
    return { account };
  }),
);

app.get(
  "/api/v1/assets",
  v1Wrap(false, (req) => {
    const hhId = String(req.query.household_id || "").trim();
    if (!hhId) throw new ApiError(400, "invalid_request", "Missing query param: household_id");
    requireHousehold(hhId);
    const assets = Array.from(store.assets.values())
      .filter((a) => a.household_id === hhId)
      .map((a) => ({ ...a, valuation: latestValuation(a.id) }));
    return { assets };
  }),
);

app.post(
  "/api/v1/assets",
  v1Wrap(true, (req) => {
    const body = req.body || {};
    const hhId = String(body.household_id || "").trim();
    if (!hhId) throw new ApiError(400, "invalid_request", "Missing field: household_id");
    const hh = requireHousehold(hhId);
    const name = typeof body.name === "string" ? body.name.trim() : "";
    const assetType = typeof body.asset_type === "string" ? body.asset_type.trim() : "";
    if (!name) throw new ApiError(400, "invalid_request", "Missing field: name");
    if (!assetType) throw new ApiError(400, "invalid_request", "Missing field: asset_type");
    const ratioStr =
      body.ownership_ratio != null && body.ownership_ratio !== ""
        ? parseDecimalStr(body.ownership_ratio, "ownership_ratio")
        : "1";
    const ratioNum = Number(ratioStr);
    if (ratioNum < 0 || ratioNum > 1) {
      throw new ApiError(400, "invalid_request", "ownership_ratio must be between 0 and 1");
    }
    const currency =
      (typeof body.currency === "string" && body.currency.trim().toUpperCase()) ||
      hh.base_currency;
    const asset = {
      id: newId("ast"),
      household_id: hhId,
      name,
      asset_type: ASSET_TYPE_ALIASES[assetType.toLowerCase()] || assetType,
      currency,
      ownership_ratio: ratioStr,
      status: "active",
      account_id: body.account_id ? String(body.account_id).trim() : null,
    };
    store.assets.set(asset.id, asset);
    saveLedgerToDisk();
    return { asset: { ...asset, valuation: null } };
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
  v1Wrap(true, (req) => {
    const asset = requireAsset(req.params.asset_id);
    const body = req.body || {};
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
    saveLedgerToDisk();
    return { valuation };
  }),
);

app.get(
  "/api/v1/liabilities",
  v1Wrap(false, (req) => {
    const hhId = String(req.query.household_id || "").trim();
    if (!hhId) throw new ApiError(400, "invalid_request", "Missing query param: household_id");
    requireHousehold(hhId);
    const liabilities = Array.from(store.liabilities.values()).filter(
      (l) => l.household_id === hhId,
    );
    return { liabilities };
  }),
);

app.post(
  "/api/v1/liabilities",
  v1Wrap(true, (req) => {
    const body = req.body || {};
    const hhId = String(body.household_id || "").trim();
    if (!hhId) throw new ApiError(400, "invalid_request", "Missing field: household_id");
    const hh = requireHousehold(hhId);
    const name = typeof body.name === "string" ? body.name.trim() : "";
    if (!name) throw new ApiError(400, "invalid_request", "Missing field: name");
    const outstanding = parseDecimalStr(body.outstanding_principal, "outstanding_principal");
    const original = parseDecimalStr(body.original_principal, "original_principal", false);
    const ratioStr =
      body.ownership_ratio != null && body.ownership_ratio !== ""
        ? parseDecimalStr(body.ownership_ratio, "ownership_ratio")
        : "1";
    if (Number(ratioStr) !== 1) {
      throw new ApiError(
        400,
        "invalid_request",
        "Liabilities only support ownership_ratio=1 (100%)",
      );
    }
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
      ownership_ratio: "1",
      status: "active",
      latest_snapshot: null,
    };
    store.liabilities.set(liability.id, liability);
    saveLedgerToDisk();
    return { liability };
  }),
);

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
  v1Wrap(true, (req) => {
    const body = req.body || {};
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
      calculation_version: "v1.0",
      net_worth: sheet.net_worth,
      total_assets: sheet.total_assets,
      total_liabilities: sheet.total_liabilities,
      created_at: new Date().toISOString(),
    };
    const list = store.snapshots.get(hhId) || [];
    list.push(snapshot);
    store.snapshots.set(hhId, list);
    saveLedgerToDisk();
    return { snapshot };
  }),
);

// Imports
app.post(
  "/api/v1/imports/preview",
  v1Wrap(false, (req) => {
    const ctype = String(req.headers["content-type"] || "").toLowerCase();
    let hhId = req.query.household_id ? String(req.query.household_id).trim() : "";
    let fileName = String(req.query.file_name || "upload.csv");
    let importType = String(req.query.import_type || "transaction");
    let rows = [];
    let headers = [];

    if (ctype.includes("text/csv")) {
      const parsed = parseCsvText(req.body);
      headers = parsed.headers;
      rows = parsed.rows;
    } else {
      const body = req.body && typeof req.body === "object" ? req.body : {};
      hhId = hhId || String(body.household_id || "").trim();
      fileName = String(body.file_name || "upload.csv");
      importType = String(body.import_type || "transaction");
      if (!Array.isArray(body.rows)) {
        throw new ApiError(400, "invalid_request", "rows must be an array");
      }
      rows = body.rows;
      for (const r of rows) {
        if (!r || typeof r !== "object") {
          throw new ApiError(400, "invalid_request", "Each row must be an object");
        }
        for (const k of Object.keys(r)) {
          if (!headers.includes(k)) headers.push(k);
        }
      }
    }

    if (!hhId) {
      throw new ApiError(400, "invalid_request", "imports/preview requires household_id");
    }
    const hh = requireHousehold(hhId);
    const mapping = detectColumns(headers, importType);

    const stagedRows = [];
    const errors = [];
    let validCount = 0;
    let invalidCount = 0;

    rows.forEach((raw, idx) => {
      const rowNum = idx + 1;
      const getField = (f) => {
        const col = mapping[f];
        return col != null ? String(raw[col] ?? "").trim() : "";
      };

      let problem = null;
      const normalized = {};

      if (importType === "transaction") {
        const d = getField("date");
        if (!d || !/^\d{4}-\d{2}-\d{2}$/.test(d)) {
          problem = `Row ${rowNum}: missing or invalid date (expected YYYY-MM-DD)`;
        } else {
          normalized.date = d;
          normalized.type = (getField("type") || "buy").toLowerCase();
          normalized.symbol = getField("symbol");
          normalized.name = getField("name");
          normalized.amount = getField("amount") || "0";
          normalized.currency = (getField("currency") || hh.base_currency).toUpperCase();
        }
      } else if (importType === "asset") {
        const nm = getField("name");
        if (!nm) {
          problem = `Row ${rowNum}: missing asset name`;
        } else {
          normalized.name = nm;
          const rawType = (getField("type") || "other").toLowerCase();
          normalized.asset_type = ASSET_TYPE_ALIASES[rawType] || "other";
          normalized.currency = (getField("currency") || hh.base_currency).toUpperCase();
          normalized.cost = getField("cost");
        }
      } else if (importType === "valuation") {
        const amt = getField("amount");
        const nm = getField("name") || getField("symbol");
        if (!amt || Number.isNaN(Number(amt))) {
          problem = `Row ${rowNum}: missing or non-numeric valuation amount`;
        } else if (!nm) {
          problem = `Row ${rowNum}: missing asset name or symbol`;
        } else {
          normalized.name = nm;
          normalized.date = getField("date") || todayISO();
          normalized.amount = amt;
          normalized.method = getField("method") || "import";
          normalized.source = getField("source") || null;
        }
      }

      if (problem) {
        invalidCount++;
        errors.push({ row_number: rowNum, status: "invalid", message: problem });
        stagedRows.push({
          row_number: rowNum,
          status: "invalid",
          data: raw,
          normalized: null,
          message: problem,
        });
      } else {
        validCount++;
        stagedRows.push({
          row_number: rowNum,
          status: "valid",
          data: raw,
          normalized,
          message: null,
        });
      }
    });

    const batchId = newId("imp");
    const batch = {
      id: batchId,
      household_id: hhId,
      file_name: fileName,
      import_type: importType,
      status: "staged",
      total_rows: rows.length,
      success_rows: 0,
      error_rows: invalidCount,
      skipped_rows: 0,
      created_at: new Date().toISOString(),
      committed_at: null,
    };
    store.importBatches.set(batchId, { batch, rows: stagedRows, errors });

    return {
      batch_id: batchId,
      detected_mapping: mapping,
      headers,
      summary: {
        total_rows: rows.length,
        counts: {
          valid: validCount,
          invalid: invalidCount,
          duplicate: 0,
          pending: 0,
        },
        problem_count: invalidCount,
        status: "staged",
      },
      rows: stagedRows.slice(0, 20),
      errors,
    };
  }),
);

app.post(
  "/api/v1/imports/commit",
  v1Wrap(true, (req) => {
    const body = req.body || {};
    const batchId = String(body.batch_id || "").trim();
    const hhId = String(body.household_id || "").trim();
    if (!batchId || !hhId) {
      throw new ApiError(400, "invalid_request", "Missing batch_id or household_id");
    }
    const hh = requireHousehold(hhId);
    const entry = store.importBatches.get(batchId);
    if (!entry) throw new ApiError(404, "not_found", `Import batch not found: ${batchId}`);
    if (entry.batch.committed_at) {
      return {
        batch_id: batchId,
        imported: entry.batch.success_rows,
        failed: entry.batch.error_rows,
        skipped: entry.batch.skipped_rows,
        details: [],
      };
    }

    let imported = 0;
    let failed = 0;
    let skipped = 0;

    for (const row of entry.rows) {
      if (row.status !== "valid" || !row.normalized) {
        failed++;
        continue;
      }
      const norm = row.normalized;
      if (entry.batch.import_type === "transaction") {
        const list = store.transactions.get(hhId) || [];
        const sig = crypto
          .createHash("sha256")
          .update(JSON.stringify(norm))
          .digest("hex")
          .slice(0, 12);
        const txId = `tx_${sig}`;
        if (list.some((t) => t.id === txId)) {
          skipped++;
        } else {
          list.push({ id: txId, household_id: hhId, ...norm });
          store.transactions.set(hhId, list);
          imported++;
        }
      } else if (entry.batch.import_type === "asset") {
        const existing = Array.from(store.assets.values()).find(
          (a) => a.household_id === hhId && a.name === norm.name,
        );
        if (existing) {
          skipped++;
        } else {
          const asset = {
            id: newId("ast"),
            household_id: hhId,
            name: norm.name,
            asset_type: norm.asset_type,
            currency: norm.currency || hh.base_currency,
            ownership_ratio: "1",
            status: "active",
            account_id: null,
          };
          store.assets.set(asset.id, asset);
          if (norm.cost && !Number.isNaN(Number(norm.cost))) {
            store.valuations.set(asset.id, [
              {
                id: newId("val"),
                asset_id: asset.id,
                valuation_date: todayISO(),
                amount: norm.cost,
                method: "import",
                quality_status: "OK",
                recorded_at: new Date().toISOString(),
                source_id: batchId,
              },
            ]);
          }
          imported++;
        }
      } else if (entry.batch.import_type === "valuation") {
        let asset = Array.from(store.assets.values()).find(
          (a) => a.household_id === hhId && a.name === norm.name,
        );
        if (!asset) {
          asset = {
            id: newId("ast"),
            household_id: hhId,
            name: norm.name,
            asset_type: "other",
            currency: hh.base_currency,
            ownership_ratio: "1",
            status: "active",
            account_id: null,
          };
          store.assets.set(asset.id, asset);
        }
        const list = store.valuations.get(asset.id) || [];
        list.push({
          id: newId("val"),
          asset_id: asset.id,
          valuation_date: norm.date,
          amount: norm.amount,
          method: norm.method,
          quality_status: "OK",
          recorded_at: new Date().toISOString(),
          source_id: norm.source || batchId,
        });
        store.valuations.set(asset.id, list);
        imported++;
      }
    }

    entry.batch.status = "committed";
    entry.batch.success_rows = imported;
    entry.batch.error_rows = failed;
    entry.batch.skipped_rows = skipped;
    entry.batch.committed_at = new Date().toISOString();
    saveLedgerToDisk();

    return { batch_id: batchId, imported, failed, skipped, details: [] };
  }),
);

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

// Market data status & refresh
app.get(
  "/api/v1/market-data/status",
  v1Wrap(false, () => {
    const market = getMarket();
    const sandbox = getSandbox();
    if (!market || !market.assets || !market.dates) {
      return { rows: [] };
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
    return { rows };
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
    return { started: true, codes: cleaned, reloaded: available };
  }),
);

// Backup export, restore, and safe clear
app.get(
  "/api/v1/backup/export",
  v1Wrap(false, (req) => {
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
    const stamp = iso.slice(0, 10).replace(/-/g, "") + "-" + iso.slice(11, 19).replace(/:/g, "");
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
  v1Wrap(true, (req) => {
    const body = req.body || {};
    const mode = body.mode === "replace" ? "replace" : "merge";
    const payload = body.payload && typeof body.payload === "object" ? body.payload : body;
    const restored = applyRestorePayload(payload, mode);
    saveLedgerToDisk();
    return { mode, restored };
  }),
);

app.post(
  "/api/v1/backup/clear",
  v1Wrap(true, (req) => {
    const body = req.body || {};
    if (body.confirm !== "CLEAR") {
      throw new ApiError(400, "invalid_request", "Confirmation string 'CLEAR' is required");
    }
    clearStoreData();
    saveLedgerToDisk();
    return { cleared: true };
  }),
);

// ---------------------------------------------------------------------------
// Static frontend + assets
// ---------------------------------------------------------------------------
app.use(express.static(PUBLIC_DIR, { maxAge: "5m" }));
app.use(express.static(DOCS_DIR, { maxAge: "5m" }));

app.get("*", (_req, res) => {
  const idx = resolveAssetPath("index.html");
  if (!idx) return res.status(404).send("index.html not found");
  res.sendFile(idx);
});

if (require.main === module) {
  app.listen(PORT, HOST, () => {
    console.log(`vlab server listening on http://${HOST}:${PORT}`);
  });
}

module.exports = { app, store, LOCAL_TOKEN, LEDGER_FILE, loadLedgerFromDisk, saveLedgerToDisk };
