/* 数字格式化与共用常量 —— 从 src/vlab/web/index.html 原样搬过来。
 *
 * 这里的口径**不能改**：面板上每个数字都必须和 Python 引擎算出来的
 * 一致（由 scripts/parity_check.js 对拍锁死）。改这里等于改口径，
 * 必须同时改 src/vlab/metrics.py 并跑对拍。
 */

/* engine metrics are decimals (0.0838 = 8.38%) */
export const f2 = (v) => (v == null || isNaN(v) ? "—" : Math.abs(v) < 1e-9 ? "0.00" : v.toFixed(2));
export const num3 = (v) => (v == null || isNaN(v) ? "—" : v.toFixed(3));
export const pct = (v) => (v == null || isNaN(v) ? "—" : (v * 100).toFixed(2) + "%");
/* already-percent values */
export const pctR = (v) => (v == null || isNaN(v) ? "—" : v.toFixed(2) + "%");
export const money = (v) =>
  v == null || isNaN(v) ? "—" : Math.round(v).toLocaleString("en-US");
export const sgn = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "flat");

export const PAL = [
  "#4c9aff", "#3ddc97", "#ffb84d", "#ff6b6b", "#a78bfa", "#4dd0e1",
  "#f472b6", "#84cc16", "#fb923c", "#e879f9", "#2dd4bf", "#facc15",
  "#60a5fa", "#f87171",
];

/* 核心策略（画粗线、图例高亮） */
export const CORE = new Set(["steve", "steve_gold"]);

/* 与原实现一致：steve / steve_gold 固定颜色，其余按位置取调色板。 */
export function colorOf(key, entries) {
  if (key === "steve") return "#0ea5e9";
  if (key === "steve_gold") return "#10b981";
  const i = entries.findIndex(([k]) => k === key);
  return PAL[(i + 3) % PAL.length];
}

/* 沙盒预设配置（与原实现一致） */
export const SB_PRESETS = {
  steve: {
    "sh511990": 15, "sh511010": 20, "sh512890": 25, "usXLF.OQ": 5,
    "sh510300": 15, "sh513100": 5, "sh518880": 10, "usUUP.OQ": 5,
  },
  "60/40": { "sh511010": 40, "sh510300": 30, "sh512890": 20, "sh518880": 10 },
  gold: { "sh518880": 30, "sh511990": 20, "sh511010": 20, "sh510300": 30 },
  cash: { "sh511990": 100 },
};
export const SB_PRESET_STEVE = SB_PRESETS.steve;

/* React 里不再需要 innerHTML，但报告里的文本可能带 & < > —— 
   任何要放进 innerHTML 的地方都必须先过这一关。 */
export function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
