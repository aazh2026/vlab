/* 家庭账本持仓 -> 策略沙盒 ETF 权重映射工具
 *
 * 1. 使用与后端 server/fx.js 完全一致的汇率基准（可通过 /api/v1/fx 动态传入）
 * 2. 优先按 asset.symbol 精确匹配沙盒行情标的（如 sh510300, usSPY.OQ）
 * 3. 无标的代码时按 asset_type 代理映射到基准 ETF，并输出清晰逐项说明
 */
import { amountToNumber } from "../api/client.js";

export const DEFAULT_CNY_FX = Object.freeze({
  CNY: 1,
  RMB: 1,
  USD: 7.24,
  EUR: 7.85,
  HKD: 0.93,
  GBP: 9.18,
  JPY: 0.048,
});

export const SANDBOX_KNOWN_CODES = [
  "sh511990",
  "sh511010",
  "sh512890",
  "sh510300",
  "sh510500",
  "sh512100",
  "sz159915",
  "sh515180",
  "sh513100",
  "sh513500",
  "sh518880",
  "usSPY.OQ",
  "usQQQ.OQ",
  "usXLF.OQ",
  "usUUP.OQ",
  "usTLT.OQ",
  "hkHSI",
];

function findKnownCode(symbol, knownList) {
  if (!symbol || typeof symbol !== "string") return null;
  const clean = symbol.trim();
  if (!clean) return null;
  const lower = clean.toLowerCase();
  const pool = knownList && knownList.length ? knownList : SANDBOX_KNOWN_CODES;
  for (const c of pool) {
    if (c.toLowerCase() === lower) return c;
  }
  return null;
}

function mapAssetToEtfWeights(asset, knownList) {
  const exact = findKnownCode(asset && asset.symbol, knownList);
  if (exact) {
    return { target: { [exact]: 1 }, matchType: "exact_symbol" };
  }
  const t = String((asset && asset.asset_type) || "").toLowerCase();
  if (t === "cash") return { target: { sh511990: 1 }, matchType: "type_proxy" };
  if (t === "bond") return { target: { sh511010: 1 }, matchType: "type_proxy" };
  if (t === "metal" || t === "gold") return { target: { sh518880: 1 }, matchType: "type_proxy" };
  if (t === "fund") return { target: { sh512890: 0.5, sh510300: 0.5 }, matchType: "type_proxy" };
  if (t === "stock") return { target: { sh510300: 0.65, "usSPY.OQ": 0.35 }, matchType: "type_proxy" };
  return { target: { sh510300: 0.4, sh511010: 0.4, sh518880: 0.2 }, matchType: "type_proxy" };
}

export function mapAssetsToSandboxWeights(assets, options = {}) {
  const fxTable = { ...DEFAULT_CNY_FX, ...(options.fxRates || {}) };
  const knownCodes = options.knownCodes || SANDBOX_KNOWN_CODES;
  const buckets = {};
  const breakdown = [];
  let totalValued = 0;
  let mappedCount = 0;
  let exactCount = 0;
  let proxyCount = 0;
  let unvaluedCount = 0;

  (assets || []).forEach((a) => {
    if (!a || a.status === "closed") return;
    const rawAmt = a.valuation ? amountToNumber(a.valuation.amount) : null;
    if (rawAmt == null || rawAmt <= 0) {
      unvaluedCount += 1;
      return;
    }
    const ratio = Number(a.ownership_ratio != null ? a.ownership_ratio : 1);
    const ccy = String(a.currency || "CNY").toUpperCase();
    const fx = fxTable[ccy] || 1;
    const valCny = rawAmt * (Number.isFinite(ratio) && ratio > 0 ? ratio : 1) * fx;
    if (valCny <= 0) return;

    totalValued += valCny;
    mappedCount += 1;
    const { target, matchType } = mapAssetToEtfWeights(a, knownCodes);
    if (matchType === "exact_symbol") exactCount += 1;
    else proxyCount += 1;

    for (const [code, share] of Object.entries(target)) {
      buckets[code] = (buckets[code] || 0) + valCny * share;
    }
    breakdown.push({
      assetId: a.id,
      name: a.name,
      symbol: a.symbol || null,
      assetType: a.asset_type,
      cnyValue: valCny,
      matchType,
      target,
    });
  });

  if (totalValued <= 0) {
    return {
      weights: {},
      totalValued: 0,
      mappedCount: 0,
      exactCount: 0,
      proxyCount: 0,
      unvaluedCount,
      breakdown: [],
    };
  }

  const weights = {};
  let sumPct = 0;
  const entries = Object.entries(buckets).sort((a, b) => b[1] - a[1]);
  entries.forEach(([code, val]) => {
    const p = Math.round((val / totalValued) * 100);
    if (p > 0) {
      weights[code] = p;
      sumPct += p;
    }
  });

  if (sumPct !== 100 && entries.length > 0) {
    const topCode = entries[0][0];
    const adj = (weights[topCode] || 0) + (100 - sumPct);
    if (adj > 0) weights[topCode] = adj;
  }

  return {
    weights,
    totalValued,
    mappedCount,
    exactCount,
    proxyCount,
    unvaluedCount,
    breakdown,
  };
}
