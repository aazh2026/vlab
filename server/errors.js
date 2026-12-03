const crypto = require("node:crypto");

class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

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

function parseOwnershipRatio(value, allowZero = true) {
  if (value == null || value === "") return "1";
  const ratioStr = parseDecimalStr(value, "ownership_ratio");
  const ratioNum = Number(ratioStr);
  if (allowZero ? ratioNum < 0 || ratioNum > 1 : ratioNum <= 0 || ratioNum > 1) {
    throw new ApiError(
      400,
      "invalid_request",
      allowZero
        ? "ownership_ratio must be between 0 and 1"
        : "ownership_ratio must be greater than 0 and at most 1",
    );
  }
  return ratioStr;
}

function formatMoneyNum(num) {
  const rounded = Math.round((num + Number.EPSILON) * 100) / 100;
  if (Object.is(rounded, -0)) return "0";
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(2);
}

module.exports = {
  ApiError,
  ASSET_TYPE_ALIASES,
  newId,
  todayISO,
  parseDateISO,
  parseDecimalStr,
  parseOwnershipRatio,
  formatMoneyNum,
};
