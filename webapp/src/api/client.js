/* /api/v1 客户端 —— 前端与后端之间**唯一**的出入口。
 *
 * 为什么单独一个文件
 * ------------------
 * 视图里各写各的 fetch，很快就会出现三种 base URL、三种令牌写法、
 * 三种错误处理 —— 于是"后端没上线"和"网络断了"看起来一模一样，
 * 用户只会看到一个白屏。这里一次把三件事做完：
 *
 *   1. base URL：默认挂在当前页面下（./api/v1），可用 window.__VLAB_API_BASE__ 覆盖；
 *   2. 令牌：写操作先 GET /session 拿 token，之后每个写请求带 X-VLAB-Token 头；
 *   3. 错误：失败一律抛 ApiError，带 code（契约里的 code，或网络/超时两种前端自造码）。
 *
 * 失败时怎么表现
 * --------------
 * · 后端不可达（fetch 抛错）→ code = "network"（服务没起来 / 静态站没有后端）
 * · 超时（AbortController）  → code = "timeout"
 * · HTTP 501                → code = "not_implemented"（这个功能还没上线）
 * · HTTP 401 / 403          → code = "unauthorized" / "forbidden"
 * · 契约里的 {ok:false,error:{code,message}} → code 直接取 error.code
 * · session 说 write_protected → 不在本地拦（见下面），真的被拒才走 forbidden / write_protected
 *
 * 关于 session.write_protected
 * ---------------------------
 * 后端当前**恒回 true**，含义是"写操作受本地令牌保护"（令牌从 /session 拿，
 * 再用 X-VLAB-Token 头带上），不是"这个部署只读、不能写"。所以前端**不能**
 * 因为这个标志就拒绝写操作 —— 那样所有新建/记账功能会永远点不动。
 * 真正被拒的写操作会以 403 / write_protected 错误回来，走下面的错误分支。
 *
 * 视图只看 err.code 就能决定显示什么，不需要自己判断 HTTP 状态码。
 * 契约见任务书：成功 {ok:true,...}，失败 {ok:false,error:{code,message}}，
 * 金额一律是**字符串**（所以用 amountToNumber 解析，解析不出来就是 null，不当 0）。
 */

/** 写操作要带的请求头（契约里规定的名字）。 */
export const TOKEN_HEADER = "X-VLAB-Token";

/** 契约约定的错误码 + 前端自己补的两种。 */
export const ERROR_CODES = {
  invalid_request: "invalid_request",
  not_found: "not_found",
  unauthorized: "unauthorized",
  forbidden: "forbidden",
  conflict: "conflict",
  not_implemented: "not_implemented",
  internal_error: "internal_error",
  /* 前端自造：不是后端说的，但视图需要区分它们 */
  network: "network",
  timeout: "timeout",
  write_protected: "write_protected",
};

/** HTTP 状态码 → 契约错误码（后端没按契约回 error.code 时的兜底）。 */
const STATUS_CODE = {
  400: ERROR_CODES.invalid_request,
  401: ERROR_CODES.unauthorized,
  403: ERROR_CODES.forbidden,
  404: ERROR_CODES.not_found,
  409: ERROR_CODES.conflict,
  501: ERROR_CODES.not_implemented,
};

/**
 * 统一的错误对象。
 *
 * 视图靠 code 区分"要令牌""没这功能""后端没起来"这三类完全不同的处境，
 * 所以 code 是必填的；message 只给人看，不给逻辑用。
 */
export class ApiError extends Error {
  constructor(code, message, extra) {
    super(message || code || "api error");
    this.name = "ApiError";
    this.code = code || ERROR_CODES.internal_error;
    this.status = (extra && extra.status) || 0;
    /** 后端自己写的错误说明（有就显示，比前端编的准） */
    this.serverMessage = (extra && extra.serverMessage) || "";
    /** 后端回的原始载荷，出问题时可以看它到底说了什么 */
    this.payload = (extra && extra.payload) || null;
    /** 这个部署是不是只读的（session.write_protected） */
    this.writeProtected = !!(extra && extra.writeProtected);
  }
}

/** base URL：默认相对当前页面，静态站上就是 <页面目录>/api/v1。 */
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

/** query 对象 → 查询串；null / undefined / 空串一律不拼进去。 */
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
 * session / 令牌
 * ------------------------------------------------------------------ */

let sessionCache = null;
let sessionPending = null;

/**
 * 取会话（顺带拿写操作要用的令牌）。
 *
 * 令牌只取一次并缓存：写操作每次都重新拉一遍 session 会让每个表单
 * 多一次往返。force=true 时强制重新拉（令牌过期后重试用）。
 */
export async function getSession(force) {
  if (!force && sessionCache) return sessionCache;
  if (!force && sessionPending) return sessionPending;
  sessionPending = (async () => {
    const body = await request("/session", { method: "GET" });
    sessionCache = {
      token: (body && body.token) || null,
      writeProtected: !!(body && body.write_protected),
    };
    return sessionCache;
  })();
  try {
    return await sessionPending;
  } finally {
    sessionPending = null;
  }
}

/** 忘掉缓存的令牌（收到 401 时调用，下次写操作会重新拿）。 */
export function clearSession() {
  sessionCache = null;
}

/* ------------------------------------------------------------------ *
 * 核心请求
 * ------------------------------------------------------------------ */

/**
 * 发一个请求，成功返回后端的 JSON 载荷（{ok:true,...}），失败抛 ApiError。
 *
 * options:
 *   method    默认 GET
 *   body      对象 → 自动 JSON 序列化
 *   query     对象 → 拼到 URL 上
 *   timeoutMs 默认 15000
 *   write     true 时先取 session 令牌并带上 X-VLAB-Token
 *   softAuth  true 时**尽量**带上令牌，但拿不到也不报错
 *              （用于"半写"接口：比如导入预览会写 staging 行，
 *               但只读部署下预览本身仍然有意义）
 *   blob      true 时返回 {blob, filename}（下载用）
 */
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
      /* softAuth：拿不到令牌就裸奔过去，让后端自己说了算 */
      if (opt.write) throw e;
      sess = null;
    }
    if (opt.write) {
      if (!sess || !sess.token) {
        throw new ApiError(ERROR_CODES.unauthorized, "no session token");
      }
    }
    if (sess && sess.token) headers[TOKEN_HEADER] = sess.token;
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
    /* fetch 抛错 = 后端没起来 / 跨域被拒 / file:// 下根本发不出去 */
    throw new ApiError(ERROR_CODES.network, String((e && e.message) || e));
  }
  clearTimeout(timer);

  if (useBlob) {
    if (!res.ok) {
      const detail = await readErrorBody(res);
      throw new ApiError(
        detail.code || STATUS_CODE[res.status] || ERROR_CODES.internal_error,
        detail.message || "HTTP " + res.status,
        { status: res.status, serverMessage: detail.message }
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
    /* 2xx 但没有 JSON：契约说每个端点都回 JSON，这里当作后端异常 */
    throw new ApiError(ERROR_CODES.internal_error, "empty or non-JSON response", {
      status: res.status,
    });
  }
  return data;
}

/** 出错时也尽量把后端说的读出来（有的错误只回一句纯文本）。 */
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

/** 从 Content-Disposition 里猜文件名（备份导出用）。 */
function filenameOf(res) {
  try {
    const cd = res.headers.get("Content-Disposition") || "";
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    if (m) return decodeURIComponent(m[1]);
  } catch (e) {
    /* 取不到就用默认名 */
  }
  return "vlab-backup.json";
}

/* ------------------------------------------------------------------ *
 * 金额解析
 * ------------------------------------------------------------------ */

/**
 * 契约里金额一律是**字符串**。这里统一解析成 number。
 *
 * 解析不出来（null / 空串 / 非数字）返回 null —— **不当成 0**。
 * 0 是一种断言："我算过，就是 0"。null 才是"我不知道"。
 */
export function amountToNumber(v) {
  if (v == null || v === "") return null;
  const n = typeof v === "number" ? v : Number(String(v).replace(/[,\s¥$]/g, ""));
  return Number.isFinite(n) ? n : null;
}

/* ------------------------------------------------------------------ *
 * 端点（一一对应契约）
 * ------------------------------------------------------------------ */

/** 健康检查：版本号与服务器时间。 */
export const getHealth = () => request("/health");

/** 会话：写操作要用的令牌 + 这个部署是不是只读。 */
export const getSessionInfo = () => request("/session");

/* 家庭 */
export const listHouseholds = () => request("/households");
export const createHousehold = (payload) => request("/households", { method: "POST", body: payload, write: true });

/* 账户 */
export const listAccounts = (householdId) => request("/accounts", { query: { household_id: householdId } });
export const createAccount = (payload) => request("/accounts", { method: "POST", body: payload, write: true });

/* 资产 */
export const listAssets = (householdId) => request("/assets", { query: { household_id: householdId } });
export const createAsset = (payload) => request("/assets", { method: "POST", body: payload, write: true });
export const listValuations = (assetId) => request("/assets/" + encodeURIComponent(assetId) + "/valuations");
export const createValuation = (assetId, payload) =>
  request("/assets/" + encodeURIComponent(assetId) + "/valuations", { method: "POST", body: payload, write: true });

/* 负债 */
export const listLiabilities = (householdId) => request("/liabilities", { query: { household_id: householdId } });
export const createLiability = (payload) => request("/liabilities", { method: "POST", body: payload, write: true });

/* 净资产 */
export const getWealthOverview = (householdId, asOf) =>
  request("/wealth/overview", { query: { household_id: householdId, as_of: asOf } });
export const getBalanceSheet = (householdId, asOf) =>
  request("/wealth/balance-sheet", { query: { household_id: householdId, as_of: asOf } });
export const getWealthHistory = (householdId) => request("/wealth/history", { query: { household_id: householdId } });
export const createSnapshot = (householdId, asOf) =>
  request("/wealth/snapshots", { method: "POST", body: { household_id: householdId, as_of: asOf }, write: true });

/* 导入 */
/* 导入预览：它会在后端写 staging 行，所以顺带带令牌（softAuth：
   只读部署下拿不到令牌也不拦着，让后端自己回话）。
   **household_id 是后端硬性要求**（归属校验与重复判定都要一个家庭），
   这里本地先查一遍：缺了就直接报 invalid_request，别让用户等一个 400。 */
export async function previewImport(payload) {
  const body = payload || {};
  if (!body.household_id) {
    throw new ApiError(
      ERROR_CODES.invalid_request,
      "imports/preview 需要 household_id"
    );
  }
  return request("/imports/preview", { method: "POST", body, softAuth: true });
}
export const commitImport = (batchId, householdId) =>
  request("/imports/commit", { method: "POST", body: { batch_id: batchId, household_id: householdId }, write: true });
export const getImport = (batchId) => request("/imports/" + encodeURIComponent(batchId));

/* 行情数据 */
export const getMarketDataStatus = () => request("/market-data/status");
export const refreshMarketData = (codes) => request("/market-data/refresh", { method: "POST", body: { codes }, write: true });

/* 备份导出（下载文件，不是 JSON）、恢复与安全清空 */
export const exportBackup = (householdId) => request("/backup/export", { query: { household_id: householdId }, blob: true });
export const restoreBackup = (payload, mode = "merge") =>
  request("/backup/restore", { method: "POST", body: { payload, mode }, write: true });
export const clearLedger = () =>
  request("/backup/clear", { method: "POST", body: { confirm: "CLEAR" }, write: true });
