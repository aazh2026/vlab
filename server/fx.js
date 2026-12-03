const fs = require("node:fs");
const path = require("node:path");

const DEFAULT_CNY_RATES = Object.freeze({
  CNY: 1,
  RMB: 1,
  USD: 7.24,
  EUR: 7.85,
  HKD: 0.93,
  GBP: 9.18,
  JPY: 0.048,
});

function readReportFxMeta(rootDir) {
  for (const dir of ["public", "docs"]) {
    const p = path.join(rootDir, dir, "report.json");
    if (!fs.existsSync(p)) continue;
    try {
      const parsed = JSON.parse(fs.readFileSync(p, "utf-8"));
      const usdCny = parsed && parsed.fx && parsed.fx.pairs && parsed.fx.pairs["USD/CNY"];
      if (usdCny) {
        return {
          as_of: usdCny.end || (parsed.generated_at ? String(parsed.generated_at).slice(0, 10) : "2026-12-01"),
          source: usdCny.source || "reference_table",
        };
      }
      if (parsed && parsed.generated_at) {
        return {
          as_of: String(parsed.generated_at).slice(0, 10),
          source: "reference_table",
        };
      }
    } catch {
      // ignore unreadable report.json
    }
  }
  return { as_of: "2026-12-01", source: "reference_table" };
}

function getEffectiveRates(store) {
  const merged = { ...DEFAULT_CNY_RATES };
  if (store && store.fxOverrides && typeof store.fxOverrides === "object") {
    for (const [k, v] of Object.entries(store.fxOverrides)) {
      const code = String(k || "").trim().toUpperCase();
      const num = Number(v);
      if (code && code !== "CNY" && code !== "RMB" && Number.isFinite(num) && num > 0) {
        merged[code] = num;
      }
    }
  }
  return merged;
}

function fxRate(store, fromCcy, toCcy) {
  const from = (fromCcy || "CNY").toUpperCase();
  const to = (toCcy || "CNY").toUpperCase();
  if (from === to) return 1;
  const rates = getEffectiveRates(store);
  const rFrom = rates[from];
  const rTo = rates[to];
  if (!rFrom || !rTo) return null;
  return rFrom / rTo;
}

module.exports = {
  DEFAULT_CNY_RATES,
  readReportFxMeta,
  getEffectiveRates,
  fxRate,
};
