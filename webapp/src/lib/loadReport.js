/* 报告加载 —— 从老页面 load() / loadOfflineReport() 搬过来。
 *
 * 三个来源，逐级降级
 * --------------------
 * 1. ``api/report``  —— 后端模式（本地服务 / 有后端的部署）
 * 2. ``report.json`` —— 静态站模式（GitHub Pages：同目录下的报告文件）
 * 3. ``data.js``     —— 离线兜底（里面是 ``window.VLAB_REPORT``）
 *
 * 为什么第 2 条不是"构建时改字符串"
 * --------------------------------
 * 老页面把 ``fetch("api/report"`` 写在 HTML 里，build_site.py 构建静态站时
 * 直接把这句话替换成 ``fetch("report.json"``。现在这段逻辑进了打包产物
 * ``app.js``（而且被 minify 过），再靠字符串替换去改它就脆得没法维护。
 * 改成**运行时按顺序试**：后端不通就试同目录的 report.json，两条都不通
 * 再退到 data.js。少一处构建期魔法，也少一处"静态站和后端口径不一致"
 * 的风险。
 *
 * 为什么必须有第 3 条兜底
 * ----------------------
 * 双击直接打开 HTML（file://）时，浏览器会用同源策略把 fetch 拦掉。
 * 没有兜底的话，「断网也能打开」这句话在文件双击场景下是假的。
 */

/* 报告来源候选，按优先级排列。相对路径 —— Pages 上与后端上都成立。 */
const REPORT_SOURCES = ["api/report", "report.json"];

async function fetchJson(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error("HTTP " + r.status + " @ " + url);
  return r.json();
}

export async function loadOfflineReport() {
  if (typeof window.VLAB_REPORT !== "undefined" && window.VLAB_REPORT) {
    return window.VLAB_REPORT;
  }
  return new Promise((resolve) => {
    const s = document.createElement("script");
    s.src = "data.js";
    s.onload = () => resolve(window.VLAB_REPORT || null);
    s.onerror = () => resolve(null);
    document.head.appendChild(s);
  });
}

/**
 * 加载报告。
 * @returns {Promise<{data: object|null, offline: boolean, error: Error|null}>}
 */
export async function loadReport() {
  let fetchErr = null;
  for (const url of REPORT_SOURCES) {
    try {
      const data = await fetchJson(url);
      return { data, offline: false, error: null };
    } catch (e) {
      /* 记下第一个错误（最可能是"没后端"），但继续往下试 */
      if (!fetchErr) fetchErr = e;
    }
  }
  const data = await loadOfflineReport();
  if (data) return { data, offline: true, error: null };
  return {
    data: null,
    offline: false,
    error: fetchErr || new Error("no report"),
  };
}
