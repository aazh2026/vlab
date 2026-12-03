const crypto = require("node:crypto");
const { ApiError } = require("./errors");
const { store, persistAsync } = require("./store");

const LOCAL_TOKEN =
  (process.env.VLAB_LOCAL_TOKEN || "").trim() ||
  crypto.randomBytes(24).toString("base64url");

const SESSION_TTL_MS = 24 * 60 * 60 * 1000;
const MAX_SESSIONS = 256;
const sessions = new Map(); // token -> { createdAt, expiresAt }
const failedAttempts = new Map(); // ip -> { count, lockedUntil }

function envPasscode() {
  return (process.env.VLAB_PASSCODE || "").trim();
}

function hasPasscodeConfigured() {
  return Boolean(
    envPasscode() ||
      (store.auth && store.auth.passcodeHash && store.auth.passcodeSalt),
  );
}

function isLoopbackRequest(req) {
  // If forwarded by a reverse proxy (e.g. Cloud Run / nginx), treat as remote
  if (req.headers["x-forwarded-for"] || req.headers["forwarded"] || req.headers["x-real-ip"]) {
    return false;
  }
  const addr = String((req.socket && req.socket.remoteAddress) || "").trim();
  return (
    addr === "127.0.0.1" ||
    addr === "::1" ||
    addr === "::ffff:127.0.0.1"
  );
}

function timingSafeEqualStr(a, b) {
  const ha = crypto.createHash("sha256").update(String(a || "")).digest();
  const hb = crypto.createHash("sha256").update(String(b || "")).digest();
  return crypto.timingSafeEqual(ha, hb);
}

function hashPasscode(passcode, saltHex) {
  return crypto.scryptSync(String(passcode), String(saltHex), 64).toString("hex");
}

function verifyPasscode(passcode) {
  if (typeof passcode !== "string" || !passcode) return false;
  const envPwd = envPasscode();
  if (envPwd && timingSafeEqualStr(passcode, envPwd)) {
    return true;
  }
  if (store.auth && store.auth.passcodeHash && store.auth.passcodeSalt) {
    const derived = hashPasscode(passcode, store.auth.passcodeSalt);
    const bufA = Buffer.from(derived, "hex");
    const bufB = Buffer.from(store.auth.passcodeHash, "hex");
    if (bufA.length === bufB.length && crypto.timingSafeEqual(bufA, bufB)) {
      return true;
    }
  }
  return false;
}

function extractToken(req) {
  const xToken = (req.get("X-VLAB-Token") || "").trim();
  if (xToken) return xToken;
  const auth = (req.get("Authorization") || "").trim();
  if (auth.toLowerCase().startsWith("bearer ")) {
    return auth.slice(7).trim();
  }
  return "";
}

function issueSessionToken() {
  if (sessions.size >= MAX_SESSIONS) {
    const oldest = sessions.keys().next().value;
    if (oldest) sessions.delete(oldest);
  }
  const token = crypto.randomBytes(24).toString("base64url");
  const now = Date.now();
  sessions.set(token, { createdAt: now, expiresAt: now + SESSION_TTL_MS });
  return token;
}

function isTokenValid(req, token) {
  if (!token) return false;
  const entry = sessions.get(token);
  if (entry) {
    if (Date.now() <= entry.expiresAt) return true;
    sessions.delete(token);
  }
  // Allow static VLAB_LOCAL_TOKEN when explicitly configured in env, or on un-passcoded loopback
  const envStatic = (process.env.VLAB_LOCAL_TOKEN || "").trim();
  if (envStatic && timingSafeEqualStr(token, envStatic)) return true;
  if (!hasPasscodeConfigured() && isLoopbackRequest(req) && timingSafeEqualStr(token, LOCAL_TOKEN)) {
    return true;
  }
  return false;
}

function authStatusFor(req) {
  const token = extractToken(req);
  const authenticated = isTokenValid(req, token);
  const loopback = isLoopbackRequest(req);
  const hasPasscode = hasPasscodeConfigured();
  const authRequired = !loopback || hasPasscode;
  return {
    is_loopback: loopback,
    has_passcode: hasPasscode,
    needs_setup: authRequired && !hasPasscode,
    auth_required: authRequired,
    authenticated,
    write_protected: true,
  };
}

function requireWriteAuth(req) {
  const token = extractToken(req);
  if (isTokenValid(req, token)) return;
  const st = authStatusFor(req);
  if (st.needs_setup) {
    throw new ApiError(
      401,
      "unauthorized",
      "Passcode setup is required before modifying data remotely",
    );
  }
  throw new ApiError(401, "unauthorized", "Write requests require a valid session token");
}

function clientKey(req) {
  const xff = req.headers["x-forwarded-for"];
  if (typeof xff === "string" && xff.trim()) {
    return xff.split(",")[0].trim();
  }
  return String((req.socket && req.socket.remoteAddress) || "unknown");
}

function getSessionHandler(req) {
  const st = authStatusFor(req);
  const provided = extractToken(req);
  if (provided && isTokenValid(req, provided)) {
    return { ...st, token: provided };
  }
  // Seamless localhost auto-session ONLY when no passcode is configured and request is genuine loopback
  if (!st.auth_required && st.is_loopback) {
    return {
      ...st,
      authenticated: true,
      token: LOCAL_TOKEN,
    };
  }
  return {
    ...st,
    token: null,
  };
}

async function setupPasscodeHandler(req) {
  if (hasPasscodeConfigured()) {
    throw new ApiError(409, "conflict", "Admin passcode is already configured");
  }
  const body = req.body || {};
  const passcode = typeof body.passcode === "string" ? body.passcode.trim() : "";
  if (passcode.length < 6) {
    throw new ApiError(400, "invalid_request", "Passcode must be at least 6 characters");
  }
  const salt = crypto.randomBytes(16).toString("hex");
  const hash = hashPasscode(passcode, salt);
  store.auth = { passcodeSalt: salt, passcodeHash: hash };
  await persistAsync();
  const token = issueSessionToken();
  return {
    token,
    authenticated: true,
    has_passcode: true,
    needs_setup: false,
    auth_required: true,
  };
}

function loginPasscodeHandler(req) {
  const ip = clientKey(req);
  const tracker = failedAttempts.get(ip);
  if (tracker && tracker.lockedUntil > Date.now()) {
    throw new ApiError(429, "rate_limited", "Too many failed attempts; wait a moment and retry");
  }
  if (!hasPasscodeConfigured()) {
    throw new ApiError(400, "invalid_request", "Passcode has not been set up yet");
  }
  const body = req.body || {};
  const passcode = typeof body.passcode === "string" ? body.passcode.trim() : "";
  if (!verifyPasscode(passcode)) {
    const nextCount = (tracker ? tracker.count : 0) + 1;
    failedAttempts.set(ip, {
      count: nextCount,
      lockedUntil: nextCount >= 5 ? Date.now() + 30_000 : 0,
    });
    throw new ApiError(401, "unauthorized", "Incorrect passcode");
  }
  failedAttempts.delete(ip);
  const token = issueSessionToken();
  return {
    token,
    authenticated: true,
    has_passcode: true,
    needs_setup: false,
    auth_required: true,
  };
}

function logoutPasscodeHandler(req) {
  const token = extractToken(req);
  if (token) sessions.delete(token);
  return { logged_out: true };
}

module.exports = {
  LOCAL_TOKEN,
  hasPasscodeConfigured,
  isLoopbackRequest,
  authStatusFor,
  requireWriteAuth,
  getSessionHandler,
  setupPasscodeHandler,
  loginPasscodeHandler,
  logoutPasscodeHandler,
};
