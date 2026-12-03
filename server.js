const express = require("express");
const {
  LEDGER_FILE,
  store,
  loadLedgerFromDisk,
  saveLedgerToDisk,
  flushSaves,
} = require("./server/store");
const { LOCAL_TOKEN } = require("./server/auth");
const { registerRoutes } = require("./server/routes");

const PORT = Number(process.env.PORT) || 3000;
const HOST = "0.0.0.0";

const app = express();
app.use(express.json({ limit: "4mb" }));
app.use(express.text({ type: ["text/csv", "text/plain"], limit: "4mb" }));

// Same-origin CORS guard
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

registerRoutes(app);

if (require.main === module) {
  const server = app.listen(PORT, HOST, () => {
    console.log(`vlab server listening on http://${HOST}:${PORT}`);
  });
  const shutdown = async () => {
    await flushSaves();
    server.close(() => process.exit(0));
  };
  process.on("SIGTERM", shutdown);
  process.on("SIGINT", shutdown);
}

module.exports = {
  app,
  store,
  LOCAL_TOKEN,
  LEDGER_FILE,
  loadLedgerFromDisk,
  saveLedgerToDisk,
  flushSaves,
};
