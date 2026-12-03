const crypto = require("node:crypto");
const { formatMoneyNum } = require("./errors");
const { fxRate } = require("./fx");
const { store } = require("./store");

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
    const ratio = Number(a.ownership_ratio != null ? a.ownership_ratio : "1");
    const safeRatio = Number.isFinite(ratio) ? ratio : 1;
    const rate = fxRate(store, a.currency, baseCcy);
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
    const baseAmt = amt * safeRatio * rate;
    totalAssets += baseAmt;
    if (String(a.asset_type).toLowerCase() === "cash") {
      valuedCashByCcy[a.currency] = (valuedCashByCcy[a.currency] || 0) + amt * safeRatio;
    }
    assetLines.push({
      asset_id: a.id,
      name: a.name,
      symbol: a.symbol || null,
      asset_type: a.asset_type,
      currency: a.currency,
      amount: val.amount,
      base_amount: formatMoneyNum(baseAmt),
      fx_rate: String(rate),
      fx_rate_date: asOf,
      ownership_ratio: String(a.ownership_ratio || "1"),
      valuation_id: val.id,
      method: val.method,
    });
  }

  for (const l of hhLiabs) {
    const amt = Number(l.outstanding_principal);
    const ratio = Number(l.ownership_ratio != null ? l.ownership_ratio : "1");
    const safeRatio = Number.isFinite(ratio) && ratio > 0 ? ratio : 1;
    const rate = fxRate(store, l.currency, baseCcy);
    if (rate == null) {
      unvalued.push({
        subject_type: "liability",
        subject_id: l.id,
        name: l.name,
        currency: l.currency,
        reason: "missing_fx_rate",
      });
      continue;
    }
    const baseAmt = amt * safeRatio * rate;
    totalLiabilities += baseAmt;
    liabilityLines.push({
      liability_id: l.id,
      name: l.name,
      currency: l.currency,
      amount: l.outstanding_principal,
      base_amount: formatMoneyNum(baseAmt),
      fx_rate: String(rate),
      ownership_ratio: String(l.ownership_ratio || "1"),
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
    store_revision: store.revision,
    cash_reconciliation: {
      from_transactions: fromTransactions,
      valued_assets: valuedAssets,
      differences,
    },
  };
}

module.exports = {
  latestValuation,
  computeBalanceSheet,
};
