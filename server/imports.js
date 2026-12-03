const crypto = require("node:crypto");
const { ApiError, ASSET_TYPE_ALIASES, newId, todayISO } = require("./errors");
const { store, persistAsync, requireHousehold } = require("./store");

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

function previewImportHandler(req) {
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
        normalized.symbol = getField("symbol") || null;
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
        normalized.symbol = getField("symbol") || null;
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
}

async function commitImportHandler(req) {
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
        (a) =>
          a.household_id === hhId &&
          (a.name === norm.name || (norm.symbol && a.symbol && a.symbol.toLowerCase() === norm.symbol.toLowerCase())),
      );
      if (existing) {
        skipped++;
      } else {
        const asset = {
          id: newId("ast"),
          household_id: hhId,
          name: norm.name,
          symbol: norm.symbol || null,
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
        (a) =>
          a.household_id === hhId &&
          (a.name === norm.name || (norm.symbol && a.symbol && a.symbol.toLowerCase() === norm.symbol.toLowerCase())),
      );
      if (!asset) {
        asset = {
          id: newId("ast"),
          household_id: hhId,
          name: norm.name,
          symbol: norm.symbol || null,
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
  await persistAsync();

  return { batch_id: batchId, imported, failed, skipped, details: [] };
}

module.exports = {
  IMPORT_TEMPLATES,
  detectColumns,
  parseCsvText,
  previewImportHandler,
  commitImportHandler,
};
