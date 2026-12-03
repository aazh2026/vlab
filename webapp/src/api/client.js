/* /api/v1 客户端 —— 前端与后端之间唯一的出入口。
 *
 * 1. base URL：默认挂载在当前页面下（./api/v1），可用 window.__VLAB_API_BASE__ 覆盖；
 * 2. 令牌：写操作先 GET /session 或 POST /auth/login 拿内存令牌（绝不写入 localStorage/sessionStorage），
 *    之后每个受保护请求带 X-VLAB-Token 头；
 * 3. 错误：失败一律抛 ApiError，带标准 code。
 */

export const TOKEN_HEADER = "X-VLAB-Token";

export const ERROR_CODES = {
  invalid_request: "invalid_request",
  not_found: "not_found",
  unauthorized: "unauthorized",
  forbidden: "forbidden",
  conflict: "conflict",
  not_implemented: "not_implemented",
  internal_error: "internal_error",
  rate_limited: "rate_limited",
  network: "network",
  timeout: "timeout",
  write_protected: "write_protected",
};

const STATUS_CODE = {
  400: ERROR_CODES.invalid_request,
  401: ERROR_CODES.unauthorized,
  403: ERROR_CODES.forbidden,
  404: ERROR_CODES.not_found,
  409: ERROR_CODES.conflict,
  429: ERROR_CODES.rate_limited,
  501: ERROR_CODES.not_implemented,
};

export class ApiError extends Error {
  constructor(code, message, extra) {
    super(message || code || "api error");
    this.name = "ApiError";
    this.code = code || ERROR_CODES.internal_error;
    this.status = (extra && extra.status) || 0;
    this.serverMessage = (extra && extra.serverMessage) || "";
    this.payload = (extra && extra.payload) || null;
    this.writeProtected = !!(extra && extra.writeProtected);
  }
}

function apiRoot() {
  if (typeof window !== "undefined" && window.__VLAB_API_BASE__) {
    return String(window.__VLAB_API_BASE__).replace(/\/+$/, "");
  }
  const base = (typeof document !== "undefined" && document.baseURI) || "/";
  try {
    return new URL("api/v1", base).toString().replace(/\/+$/, "");
  } catch (e) {
    return "/api/v1";
  }
}

function queryString(query) {
  if (!query) return "";
  const parts = [];
  for (const key of Object.keys(query)) {
    const v = query[key];
    if (v == null || v === "") continue;
    if (Array.isArray(v)) {
      for (const one of v) {
        if (one == null || one === "") continue;
        parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(one));
      }
    } else {
      parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(v));
    }
  }
  return parts.join("&");
}

function buildUrl(path, query) {
  const root = apiRoot();
  const tail = String(path || "").replace(/^\/+/, "");
  const url = tail ? root + "/" + tail : root + "/";
  const qs = queryString(query);
  if (!qs) return url;
  return url + (url.indexOf("?") === -1 ? "?" : "&") + qs;
}

/* ------------------------------------------------------------------ *
 * 内存会话 / 令牌管理（不持久化到 localStorage）
 * ------------------------------------------------------------------ */

let sessionCache = null;
let sessionPending = null;
const authListeners = new Set();

function notifyAuthListeners() {
  for (const fn of authListeners) {
    try {
      fn(sessionCache);
    } catch {
      /* ignore */
    }
  }
}

export function subscribeAuthChange(fn) {
  authListeners.add(fn);
  return () => authListeners.delete(fn);
}

export function getCachedSession() {
  return sessionCache;
}

export function setSessionAuth(body) {
  if (!body) return;
  sessionCache = {
    token: body.token || null,
    writeProtected: body.write_protected !== false,
    authRequired: !!body.auth_required,
    needsSetup: !!body.needs_setup,
    hasPasscode: !!body.has_passcode,
    authenticated: !!body.authenticated || !!body.token,
  };
  notifyAuthListeners();
}

export async function getSession(force) {
  if (!force && sessionCache) return sessionCache;
  if (!force && sessionPending) return sessionPending;
  sessionPending = (async () => {
    const headers = sessionCache && sessionCache.token ? { [TOKEN_HEADER]: sessionCache.token } : undefined;
    const body = await request("/session", { method: "GET", headers });
    setSessionAuth(body);
    return sessionCache;
  })();
  try {
    return await sessionPending;
  } finally {
    sessionPending = null;
  }
}

export function clearSession() {
  sessionCache = null;
  notifyAuthListeners();
}

/* ------------------------------------------------------------------ *
 * 核心请求
 * ------------------------------------------------------------------ */

export async function request(path, options) {
  const opt = options || {};
  const method = opt.method || "GET";
  const timeoutMs = opt.timeoutMs || 15000;
  const useBlob = !!opt.blob;

  const headers = { Accept: useBlob ? "*/*" : "application/json" };
  if (opt.body != null && !useBlob) headers["Content-Type"] = "application/json";
  if (opt.headers) Object.assign(headers, opt.headers);

  if (opt.write || opt.softAuth) {
    let sess = null;
    try {
      sess = await getSession();
    } catch (e) {
      if (opt.write) throw e;
      sess = null;
    }
    if (opt.write && (!sess || !sess.token)) {
      throw new ApiError(
        ERROR_CODES.unauthorized,
        sess && sess.needsSetup
          ? "Passcode setup is required before modifying data"
          : "Authentication required to modify ledger data",
        { status: 401, payload: sess },
      );
    }
    if (sess && sess.token && !headers[TOKEN_HEADER]) {
      headers[TOKEN_HEADER] = sess.token;
    }
  }

  const url = buildUrl(path, opt.query);
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);

  let res;
  try {
    res = await fetch(url, {
      method,
      headers,
      body: opt.body == null ? undefined : useBlob ? opt.body : JSON.stringify(opt.body),
      signal: ctrl.signal,
      credentials: "same-origin",
    });
  } catch (e) {
    clearTimeout(timer);
    if (e && e.name === "AbortError") {
      throw new ApiError(ERROR_CODES.timeout, "request timed out after " + timeoutMs + "ms");
    }
    throw new ApiError(ERROR_CODES.network, String((e && e.message) || e));
  }
  clearTimeout(timer);

  if (res.status === 401 && (opt.write || opt.softAuth)) {
    clearSession();
  }

  if (useBlob) {
    if (!res.ok) {
      const detail = await readErrorBody(res);
      throw new ApiError(
        detail.code || STATUS_CODE[res.status] || ERROR_CODES.internal_error,
        detail.message || "HTTP " + res.status,
        { status: res.status, serverMessage: detail.message },
      );
    }
    return { blob: await res.blob(), filename: filenameOf(res) };
  }

  const text = await res.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (e) {
      data = null;
    }
  }

  if (!res.ok || (data && data.ok === false)) {
    const err = (data && data.error) || {};
    const code =
      err.code ||
      STATUS_CODE[res.status] ||
      (res.status >= 500 ? ERROR_CODES.internal_error : ERROR_CODES.invalid_request);
    throw new ApiError(code, err.message || "HTTP " + res.status, {
      status: res.status,
      serverMessage: err.message || "",
      payload: data,
    });
  }

  if (data == null) {
    throw new ApiError(ERROR_CODES.internal_error, "empty or non-JSON response", {
      status: res.status,
    });
  }
  return data;
}

async function readErrorBody(res) {
  try {
    const text = await res.text();
    if (!text) return { code: null, message: "" };
    try {
      const data = JSON.parse(text);
      const err = (data && data.error) || {};
      return { code: err.code || null, message: err.message || "" };
    } catch (e) {
      return { code: null, message: text.slice(0, 300) };
    }
  } catch (e) {
    return { code: null, message: "" };
  }
}

function filenameOf(res) {
  try {
    const cd = res.headers.get("Content-Disposition") || "";
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    if (m) return decodeURIComponent(m[1]);
  } catch (e) {
    /* default fallback */
  }
  return "vlab-backup.json";
}

export function amountToNumber(v) {
  if (v == null || v === "") return null;
  const n = typeof v === "number" ? v : Number(String(v).replace(/[,\s¥$]/g, ""));
  return Number.isFinite(n) ? n : null;
}

/* ------------------------------------------------------------------ *
 * 端点（与后端 routes.js 对应）
 * ------------------------------------------------------------------ */

export const getHealth = () => request("/health");

export const getSessionInfo = async () => {
  const body = await getSession(true);
  return body;
};

export const getAuthStatus = () =>
  request("/auth/status", {
    headers: sessionCache && sessionCache.token ? { [TOKEN_HEADER]: sessionCache.token } : undefined,
  });

export const setupPasscode = async (passcode) => {
  const res = await request("/auth/setup", { method: "POST", body: { passcode } });
  setSessionAuth(res);
  return res;
};

export const loginPasscode = async (passcode) => {
  const res = await request("/auth/login", { method: "POST", body: { passcode } });
  setSessionAuth(res);
  return res;
};

export const logoutPasscode = async () => {
  try {
    await request("/auth/logout", {
      method: "POST",
      headers: sessionCache && sessionCache.token ? { [TOKEN_HEADER]: sessionCache.token } : undefined,
    });
  } finally {
    clearSession();
  }
};

/* 汇率 */
export const getFxRates = () => request("/fx");
export const updateFxRates = (rates) =>
  request("/fx", { method: "PUT", body: { rates }, write: true });

/* 家庭 */
export const listHouseholds = () => request("/households");
export const createHousehold = (payload) =>
  request("/households", { method: "POST", body: payload, write: true });

/* 账户 */
export const listAccounts = (householdId) =>
  request("/accounts", { query: { household_id: householdId } });
export const createAccount = (payload) =>
  request("/accounts", { method: "POST", body: payload, write: true });
export const deleteAccount = (accountId) =>
  request("/accounts/" + encodeURIComponent(accountId), { method: "DELETE", write: true });

/* 资产与估值 */
export const listAssets = (householdId) =>
  request("/assets", { query: { household_id: householdId } });
export const createAsset = (payload) =>
  request("/assets", { method: "POST", body: payload, write: true });
export const updateAsset = (assetId, payload) =>
  request("/assets/" + encodeURIComponent(assetId), { method: "PATCH", body: payload, write: true });
export const deleteAsset = (assetId) =>
  request("/assets/" + encodeURIComponent(assetId), { method: "DELETE", write: true });

export const listValuations = (assetId) =>
  request("/assets/" + encodeURIComponent(assetId) + "/valuations");
export const createValuation = (assetId, payload) =>
  request("/assets/" + encodeURIComponent(assetId) + "/valuations", {
    method: "POST",
    body: payload,
    write: true,
  });
export const deleteValuation = (assetId, valId) =>
  request(
    "/assets/" + encodeURIComponent(assetId) + "/valuations/" + encodeURIComponent(valId),
    { method: "DELETE", write: true },
  );

/* 负债 */
export const listLiabilities = (householdId) =>
  request("/liabilities", { query: { household_id: householdId } });
export const createLiability = (payload) =>
  request("/liabilities", { method: "POST", body: payload, write: true });
export const updateLiability = (liabilityId, payload) =>
  request("/liabilities/" + encodeURIComponent(liabilityId), {
    method: "PATCH",
    body: payload,
    write: true,
  });
export const deleteLiability = (liabilityId) =>
  request("/liabilities/" + encodeURIComponent(liabilityId), {
    method: "DELETE",
    write: true,
  });

/* 净资产与快照 */
export const getWealthOverview = (householdId, asOf) =>
  request("/wealth/overview", { query: { household_id: householdId, as_of: asOf } });
export const getBalanceSheet = (householdId, asOf) =>
  request("/wealth/balance-sheet", { query: { household_id: householdId, as_of: asOf } });
export const getWealthHistory = (householdId) =>
  request("/wealth/history", { query: { household_id: householdId } });
export const createSnapshot = (householdId, asOf) =>
  request("/wealth/snapshots", {
    method: "POST",
    body: { household_id: householdId, as_of: asOf },
    write: true,
  });
export const deleteSnapshot = (snapshotId) =>
  request("/wealth/snapshots/" + encodeURIComponent(snapshotId), {
    method: "DELETE",
    write: true,
  });

/* 导入 */
export async function previewImport(payload) {
  const body = payload || {};
  if (!body.household_id) {
    throw new ApiError(ERROR_CODES.invalid_request, "imports/preview 需要 household_id");
  }
  return request("/imports/preview", { method: "POST", body, softAuth: true });
}
export const commitImport = (batchId, householdId) =>
  request("/imports/commit", {
    method: "POST",
    body: { batch_id: batchId, household_id: householdId },
    write: true,
  });
export const getImport = (batchId) =>
  request("/imports/" + encodeURIComponent(batchId));

/* 行情数据 */
export const getMarketDataStatus = () => request("/market-data/status");
export const refreshMarketData = (codes) =>
  request("/market-data/refresh", { method: "POST", body: { codes }, write: true });

/* 备份导出、恢复与清空 */
export const exportBackup = (householdId) =>
  request("/backup/export", {
    query: { household_id: householdId },
    blob: true,
    softAuth: true,
  });
export const restoreBackup = (payload, mode = "merge") =>
  request("/backup/restore", { method: "POST", body: { payload, mode }, write: true });
export const clearLedger = () =>
  request("/backup/clear", { method: "POST", body: { confirm: "CLEAR" }, write: true });
