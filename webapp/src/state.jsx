/* 应用状态 —— 把原来那个可变对象 S 变成 reducer + context。
 *
 * 为什么不用"可变全局对象 + forceUpdate"
 * ------------------------------------
 * 那样能少写很多代码，但组件拿到的 props 不会随状态变化而重渲染，
 * React 的心智模型也就没了。这里的取舍是：状态只走 reducer，
 * 组件只读 state —— 于是"哪一处改了数据"永远有唯一答案。
 *
 * 仍然保留 window.VLAB_STATE
 * -------------------------
 * 浏览器控制台调试与 scripts/browser_check.js / mobile_check.js /
 * backend_check.js 都读它（看沙盒跑在哪、结果是什么）。
 * 这是面板的卖点之一，不能因为换架构就丢掉。
 */
import React, { createContext, useContext, useEffect, useMemo, useReducer } from "react";
import { makeI18n } from "./lib/i18n.js";
import { SB_PRESET_STEVE } from "./lib/format.js";

const STORAGE_KEY = "vlab.ui.v1";

export const VIEWS = [
  { id: "dashboard", zh: "回测面板", en: "Backtest dashboard" },
  { id: "ledger", zh: "账本", en: "Ledger" },
  { id: "import", zh: "导入中心", en: "Import center" },
  { id: "data", zh: "数据中心", en: "Data center" },
  { id: "settings", zh: "设置", en: "Settings" },
];

export const initialState = {
  lang: "zh",
  theme: "dark",
  view: "dashboard",
  dashTab: "overview",
  win: "A",
  focus: "steve_gold",
  sortKey: "cagr",
  sortDir: -1,
  propScn: "base",
  customPresets: {},
  hidden: new Set(), // 被隐藏的策略 key（与原实现 S.hidden 一致，是 Set 不是数组）
  data: null,
  offline: false,
  loadError: null,
  sb: {
    weights: { ...SB_PRESET_STEVE },
    win: "A",
    rebal: "monthly",
    cash0: 1000000,
    cashApy: 0,
    overlayOnMain: false,
    result: null,
    busy: false,
    error: null,
    universe: null,
    mode: null,
    backendAlive: null, // null=还没探 / true=后端在 / false=只有纯前端
  },
};

/* 需要记住的界面偏好（切页、刷新都不丢） */
const PERSIST_KEYS = [
  "lang",
  "theme",
  "view",
  "dashTab",
  "win",
  "focus",
  "sortKey",
  "sortDir",
  "propScn",
  "customPresets",
];

function loadPersisted() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const obj = JSON.parse(raw);
    return obj && typeof obj === "object" ? obj : {};
  } catch (e) {
    /* file:// 下 localStorage 可能抛（opaque origin）—— 存不住就算了 */
    return {};
  }
}

function persist(state) {
  try {
    const out = {};
    for (const k of PERSIST_KEYS) out[k] = state[k];
    out.sb = {
      weights: state.sb.weights,
      win: state.sb.win,
      rebal: state.sb.rebal,
      cash0: state.sb.cash0,
      cashApy: state.sb.cashApy,
      overlayOnMain: !!state.sb.overlayOnMain,
    };
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(out));
  } catch (e) {
    /* 存不进去不影响功能 */
  }
}

export function reducer(state, action) {
  switch (action.type) {
    case "setLang":
      return { ...state, lang: action.lang };
    case "setTheme":
      return { ...state, theme: action.theme };
    case "setView":
      return { ...state, view: action.view };
    case "setDashTab":
      return { ...state, dashTab: action.tab };
    case "setWin":
      /* 换窗口要清掉隐藏集合 —— 隐藏的是"这条曲线"，跨窗口没有意义 */
      return { ...state, win: action.win, hidden: new Set() };
    case "setFocus":
      return { ...state, focus: action.focus };
    case "toggleHidden": {
      const hidden = new Set(state.hidden);
      if (hidden.has(action.key)) hidden.delete(action.key);
      else hidden.add(action.key);
      return { ...state, hidden };
    }
    case "setSort":
      return { ...state, sortKey: action.key, sortDir: action.dir };
    case "setPropScn":
      return { ...state, propScn: action.scn };
    case "setCustomPresets":
      return { ...state, customPresets: action.presets || {} };
    case "setData":
      return { ...state, data: action.data, offline: !!action.offline, loadError: null };
    case "setLoadError":
      return { ...state, loadError: action.error };
    case "setSb":
      return { ...state, sb: { ...state.sb, ...action.patch } };
    default:
      return state;
  }
}

const AppCtx = createContext(null);

export function AppProvider({ children }) {
  const [state, dispatch] = useReducer(reducer, initialState, (init) => {
    const saved = loadPersisted();
    const sbSaved = saved.sb && typeof saved.sb === "object" ? saved.sb : {};
    return {
      ...init,
      ...PERSIST_KEYS.reduce((acc, k) => (saved[k] == null ? acc : { ...acc, [k]: saved[k] }), {}),
      hidden: new Set(),
      sb: {
        ...init.sb,
        ...(sbSaved.weights ? { weights: sbSaved.weights } : {}),
        ...(sbSaved.win ? { win: sbSaved.win } : {}),
        ...(sbSaved.rebal ? { rebal: sbSaved.rebal } : {}),
        ...(sbSaved.cash0 != null ? { cash0: sbSaved.cash0 } : {}),
        ...(sbSaved.cashApy != null ? { cashApy: sbSaved.cashApy } : {}),
        ...(sbSaved.overlayOnMain != null ? { overlayOnMain: !!sbSaved.overlayOnMain } : {}),
      },
    };
  });

  useEffect(() => {
    persist(state);
  }, [state]);

  useEffect(() => {
    /* 控制台调试与 E2E 脚本都读这个对象 */
    window.VLAB_STATE = state;
  }, [state]);

  const i18n = useMemo(() => makeI18n(state.lang), [state.lang]);
  const value = useMemo(() => ({ state, dispatch, i18n }), [state, i18n]);
  return <AppCtx.Provider value={value}>{children}</AppCtx.Provider>;
}

export function useApp() {
  const ctx = useContext(AppCtx);
  if (!ctx) throw new Error("useApp 必须在 AppProvider 里面用");
  return ctx;
}
