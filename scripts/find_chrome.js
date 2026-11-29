/* 跨平台找 Chrome / Locate a Chrome binary.
 *
 * 本机是 macOS，CI 是 Linux —— 硬编码 macOS 路径会让这些端到端测试
 * 只能在开发机上跑，于是它们会慢慢腐烂，最后没人再跑。
 * 这里按"环境变量 → 常见安装位置"的顺序找。
 */
"use strict";

const fs = require("fs");

const CANDIDATES = [
  process.env.CHROME_PATH,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "/snap/bin/chromium",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
];

function findChrome() {
  for (const p of CANDIDATES) {
    if (p && fs.existsSync(p)) return p;
  }
  return null;
}

function requireChrome() {
  const c = findChrome();
  if (!c) {
    console.error(
      "✗ 找不到 Chrome。请设置 CHROME_PATH，或安装 google-chrome / chromium。"
    );
    process.exit(3);
  }
  return c;
}

/** 无头 Chrome 的基础参数。CI 容器里常需要 --no-sandbox。 */
function headlessFlags() {
  const flags = [
    "--headless=new",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-gpu",
  ];
  if (process.env.CHROME_NO_SANDBOX === "1") {
    // GitHub Actions / Docker 里以受限用户运行时必需
    flags.push("--no-sandbox", "--disable-dev-shm-usage");
  }
  const extra = (process.env.CHROME_FLAGS || "").trim();
  if (extra) flags.push(...extra.split(/\s+/));
  return flags;
}

module.exports = { findChrome, requireChrome, headlessFlags };
