/* 沙盒数据通道 —— 把原实现 src/vlab/web/index.html 里的
 *   sbLoadMarket / sbBackendAlive / sbLoadUniverse / sbRun
 * 拆成可复用、可测试的模块（面板组件只管渲染）。
 *
 * 为什么单独一个文件
 * ------------------
 * 原实现把"取数"和"渲染"写在同一个函数里（sbRun 里先 fetch 后端、
 * 失败再退回浏览器里的 sandbox.js）。这段"选择逻辑"是沙盒最要紧的
 * 一段代码：两条路算出来的数字必须**完全一致**，否则"静态站和本地
 * 服务数字不一样"就会变成没人能解释的问题。
 * 一致性由 scripts/parity_check.js 对拍锁死（6376 项）。
 * 把这段逻辑单独放一个文件，就是为了让 React 版和原版逐行对照。
 *
 * 两种运行模式
 * ------------
 *   后端模式   POST api/sandbox       → Python 引擎算 → mode="backend"
 *   纯前端模式 浏览器里跑 window.VLAB_SANDBOX.analyzeWeights
 *                                    → mode="frontend"
 * 静态托管（GitHub Pages）没有后端，纯前端是它唯一的活路。
 *
 * 为什么用 window.VLAB_SANDBOX 而不是 import
 * ------------------------------------------
 * sandbox.js 不是 npm 包，是通过 <script src="sandbox.js"> 挂在 window 上的
 * 全局对象。import 进 bundle 会把它复制一份，scripts/parity_check.js 靠的是
 * 仓库里那份文件 —— 两份代码一旦分叉，对拍就失去意义。所以这里只读全局，
 * 不 import、不修改。
 */

const MARKET_URL = "market.js";
const UNIVERSE_URL = "api/universe";
const SANDBOX_URL = "api/sandbox";

/* market.js 的加载结果（含 null）缓存起来。
   原实现用 SB_MARKET / SB_MARKET_LOADED 两个变量，这里合并成一个
   Promise：并发调用只会真正加载一次。 */
let marketPromise = null;

/* 后端可用性探测结果：null=还没探过，true=后端在，false=只有纯前端。
   对应原实现的 SB_BACKEND_OK。 */
let backendOk = null;
let backendProbe = null;

/* ------------------------------------------------------------------
 * 行情矩阵（market.js）
 * ------------------------------------------------------------------ */

/**
 * 取随站点发布的行情矩阵。
 * @returns {Promise<Object|null>} window.VLAB_MARKET 的内容；取不到就 null
 *
 * 对应原实现 sbLoadMarket()：
 *   先看 <script src="market.js"> 注入的 window.VLAB_MARKET；
 *   没有就 fetch 一次（file:// 双击打开时 script 标签也能工作，
 *   某些环境两者皆失败 —— 那就明确返回 null，让面板给出错误提示，
 *   而不是假装能跑）。
 */
export function loadSandboxMarket() {
  if (marketPromise) return marketPromise;
  marketPromise = (async () => {
    if (typeof window !== "undefined" && window.VLAB_MARKET) {
      return window.VLAB_MARKET;
    }
    try {
      const r = await fetch(MARKET_URL, { cache: "no-store" });
      if (!r.ok) return null;
      const txt = await r.text();
      // market.js 是 "window.VLAB_MARKET = {...};" 形式 —— 抠出 JSON
      const json = txt.slice(txt.indexOf("{"), txt.lastIndexOf("}") + 1);
      return JSON.parse(json);
    } catch (e) {
      /* 保持 null —— 后面会给出明确的错误提示 */
      return null;
    }
  })();
  return marketPromise;
}

/* ------------------------------------------------------------------
 * 后端可用性
 * ------------------------------------------------------------------ */

/**
 * 后端模式是否可用：先试一次，失败就永久降级到纯前端。
 * 对应原实现 sbBackendAlive()。
 * @returns {Promise<boolean>}
 */
export function probeBackend() {
  if (backendOk !== null) return Promise.resolve(backendOk);
  if (backendProbe) return backendProbe;
  backendProbe = (async () => {
    try {
      const r = await fetch(`${UNIVERSE_URL}?window=A`, { cache: "no-store" });
      backendOk = !!r.ok;
    } catch (e) {
      backendOk = false;
    }
    return backendOk;
  })();
  return backendProbe;
}

/**
 * 明确把后端标记成不可用。
 * 原实现里 sbRun 在 POST api/sandbox 失败时直接改写 SB_BACKEND_OK = false，
 * 这里保留同样的"永久降级"语义（免得每次点按钮都去撞一次 404）。
 */
export function markBackendDown() {
  backendOk = false;
}

/* ------------------------------------------------------------------
 * 可投资状态（universe）
 * ------------------------------------------------------------------ */

/**
 * 取某个窗口下每个标的的可投资状态。
 * 对应原实现 sbLoadUniverse()：后端活着就问后端要，否则用
 * sandbox.js 在浏览器里从行情矩阵算，都没有就用报告里的 universe 兜底。
 *
 * @param {Object} [opts]
 * @param {string} [opts.win] 窗口 key（A / B）
 * @param {Array}  [opts.fallback] 报告里的 D.universe（兜底用）
 * @returns {Promise<Array>}
 */
export async function loadSandboxUniverse({ win = "A", fallback = [] } = {}) {
  if (await probeBackend()) {
    try {
      const r = await fetch(`${UNIVERSE_URL}?window=${encodeURIComponent(win)}`, {
        cache: "no-store",
      });
      if (r.ok) {
        const j = await r.json();
        return j.universe || [];
      }
    } catch (e) {
      /* 落到纯前端模式 */
    }
  }
  /* --- 纯前端模式：用 sandbox.js 从 market.js 算可投资状态 --- */
  const m = await loadSandboxMarket();
  if (m && typeof window !== "undefined" && window.VLAB_SANDBOX) {
    try {
      return window.VLAB_SANDBOX.universeAvailability(m, win);
    } catch (e) {
      /* 落到下面的兜底 */
    }
  }
  if (fallback && fallback.length) {
    return fallback.map((u) => ({
      code: u.code,
      name: u.name,
      name_en: u.name_en,
      class: u.class,
      listed_at_start: true,
      first_date: null,
      has_data: true,
    }));
  }
  return [];
}

/* ------------------------------------------------------------------
 * 跑回测
 * ------------------------------------------------------------------ */

/**
 * 跑一次回测：后端优先，失败自动退回纯前端。
 * 对应原实现 sbRun() 的那一段 fetch + 降级逻辑。
 *
 * @param {Object} req  {weights, window, rebal, cash0, split_ratio, cash_apy}
 * @param {Function} t  i18n.t(zh, en) —— 用来本地化"行情数据缺失"这句错误
 * @returns {Promise<{mode: string|null, result: Object}>}
 *          mode = "backend" | "frontend" | null（没跑成）
 */
export async function runSandbox(req, t) {
  const tr = typeof t === "function" ? t : (_zh, en) => en;

  /* 优先走后端（数字与本地服务完全一致） */
  if (await probeBackend()) {
    try {
      const r = await fetch(SANDBOX_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
      });
      if (r.ok) {
        return { mode: "backend", result: await r.json() };
      }
      // 后端存在但这个路由不可用（纯静态托管）→ 降级
      markBackendDown();
    } catch (e) {
      markBackendDown();
    }
  }

  /* --- 纯前端模式：浏览器里直接回测 --- */
  const m = await loadSandboxMarket();
  if (!m || typeof window === "undefined" || !window.VLAB_SANDBOX) {
    return {
      mode: null,
      result: {
        error: tr(
          "无法加载行情数据（market.js）。纯前端沙盒需要随站点发布的行情矩阵。",
          "Could not load market data (market.js). The in-browser sandbox " +
          "needs the price matrix published with the site.",
        ),
      },
    };
  }
  try {
    const result = window.VLAB_SANDBOX.analyzeWeights(m, req.weights, {
      window: req.window,
      rebal: req.rebal,
      cash0: req.cash0,
      splitRatio: req.split_ratio,
      cashApy: req.cash_apy,
    });
    return { mode: "frontend", result };
  } catch (e) {
    /* 原实现这里是 S.sb.result = { error: String(e) }，运行模式保持不变 */
    return { mode: null, result: { error: String(e) } };
  }
}
