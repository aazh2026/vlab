/* 应用外壳 —— 视图路由 + 3区顶栏 + 工作区控制条 + 结构化子标签架构 */
import React, { useEffect, useState } from "react";
import { useApp, VIEWS } from "./state.jsx";
import { loadReport } from "./lib/loadReport.js";
import { KpiRow } from "./panels/KpiRow.jsx";
import { CurvePanel } from "./panels/CurvePanel.jsx";
import { DrawdownPanel } from "./panels/DrawdownPanel.jsx";
import { YearlyPanel } from "./panels/YearlyPanel.jsx";
import { StrategyTable } from "./panels/StrategyTable.jsx";
import { AllocationPanel } from "./panels/AllocationPanel.jsx";
import { BugsPanel } from "./panels/BugsPanel.jsx";
import { MethodPanel } from "./panels/MethodPanel.jsx";
import { DataPanel } from "./panels/DataPanel.jsx";
import { SelfCheckPanel } from "./panels/SelfCheckPanel.jsx";
import { PropertyPanel } from "./panels/PropertyPanel.jsx";
import { SandboxPanel } from "./panels/SandboxPanel.jsx";
import { DataConfidence } from "./panels/DataConfidence.jsx";
import { LedgerView } from "./views/LedgerView.jsx";
import { ImportView } from "./views/ImportView.jsx";
import { DataCenterView } from "./views/DataCenterView.jsx";
import { SettingsView } from "./views/SettingsView.jsx";

const VIEW_META = {
  dashboard: {
    kickerZh: "量化研究 · 双窗口回测与家庭资产台账",
    kickerEn: "Quantitative Research · Dual-Window Backtest",
    titleZh: "资产配置回测实验室",
    titleEn: "Portfolio Backtesting Lab",
    subZh: "双窗口诚实口径 · 每个历史缺陷都有回归测试钉死 · 全部数字可本地复现",
    subEn: "Two honest evaluation windows · Every historical bug pinned by a regression test · Locally reproducible",
  },
  ledger: {
    kickerZh: "家庭财富 · 账户、资产、负债与净值快照",
    kickerEn: "Family Wealth · Accounts, Assets & Liabilities",
    titleZh: "家庭资产账本",
    titleEn: "Household Wealth Ledger",
    subZh: "按本位币统一折算净资产，追踪资产结构、负债敞口与历史估值快照",
    subEn: "Consolidated net worth in base currency with asset mix, liabilities, and historical snapshots",
  },
  import: {
    kickerZh: "数据管线 · CSV / JSON 流水与持仓导入",
    kickerEn: "Data Pipeline · CSV / JSON Ingestion",
    titleZh: "数据导入中心",
    titleEn: "Import Center",
    subZh: "先预检校验格式与去重键，确认无误后再提交写入本地账本",
    subEn: "Preview schema validation and deduplication keys before committing records to the ledger",
  },
  data: {
    kickerZh: "可观测性 · 行情覆盖、汇率校验与系统快照",
    kickerEn: "Observability · Market Coverage & Backups",
    titleZh: "数据源与校验中心",
    titleEn: "Data Center",
    subZh: "查看本地行情覆盖度、汇率换算状态、历史净值归因与 JSON 备份导出",
    subEn: "Inspect market series coverage, FX status, net-worth attribution, and JSON backup export",
  },
  settings: {
    kickerZh: "工作台配置 · 语言、主题、家庭账户与接口自检",
    kickerEn: "Workspace Preferences · Locale, Theme & Diagnostics",
    titleZh: "系统设置",
    titleEn: "Settings",
    subZh: "管理界面显示偏好、切换当前默认家庭及核验本地服务运行状态",
    subEn: "Configure display language, theme, active household, and backend diagnostics",
  },
};

function TopBar({ onSandbox }) {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;

  return (
    <header className="topbar">
      <a
        className="brand"
        href="#top"
        onClick={(e) => {
          e.preventDefault();
          dispatch({ type: "setView", view: "dashboard" });
        }}
      >
        vlab
      </a>
      <nav className="topnav" aria-label={t("主导航", "Primary navigation")}>
        {VIEWS.map((v) => (
          <button
            key={v.id}
            type="button"
            className={"topnav-link" + (state.view === v.id ? " on" : "")}
            onClick={() => dispatch({ type: "setView", view: v.id })}
          >
            {t(v.zh, v.en)}
          </button>
        ))}
      </nav>
      <button id="btn-sandbox" type="button" className="cta topbar-cta" onClick={onSandbox}>
        {t("自定义沙盒", "Strategy sandbox")}
      </button>
    </header>
  );
}

function WorkspaceBar() {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;
  const [rebuilding, setRebuilding] = useState(false);
  const [backendAlive, setBackendAlive] = useState(null);

  useEffect(() => {
    let alive = false;
    fetch("api/universe?window=A", { cache: "no-store" })
      .then((r) => {
        alive = !!r.ok;
      })
      .catch(() => {
        alive = false;
      })
      .finally(() => setBackendAlive(alive));
  }, []);

  const onRebuild = async () => {
    setRebuilding(true);
    try {
      await fetch("api/rebuild", { method: "POST" });
    } catch (e) {
      /* ignore when static */
    } finally {
      setRebuilding(false);
      window.location.reload();
    }
  };

  const meta = VIEW_META[state.view] || VIEW_META.dashboard;
  const nextTheme = state.theme === "light" ? "dark" : "light";

  return (
    <div className="workspace-bar">
      <div className="workspace-title">
        <div className="workspace-kicker">{t(meta.kickerZh, meta.kickerEn)}</div>
        <h1>{t(meta.titleZh, meta.titleEn)}</h1>
        <p className="sub">{t(meta.subZh, meta.subEn)}</p>
      </div>
      <div className="workspace-controls">
        <button
          type="button"
          className="ghost"
          title={t("切换明暗主题", "Toggle color theme")}
          onClick={() => dispatch({ type: "setTheme", theme: nextTheme })}
        >
          {state.theme === "light" ? t("深色主题", "Dark") : t("浅色主题", "Light")}
        </button>
        <button
          id="btn-lang"
          type="button"
          className="ghost"
          title={state.lang === "zh" ? "Switch to English" : "切换到中文"}
          onClick={() =>
            dispatch({ type: "setLang", lang: state.lang === "zh" ? "en" : "zh" })
          }
        >
          {state.lang === "zh" ? "EN" : "ZH"}
        </button>
        <button
          id="btn-rebuild"
          type="button"
          onClick={onRebuild}
          disabled={rebuilding || !backendAlive}
          hidden={!backendAlive}
          title={t("重载本地静态行情与报告缓存", "Reload bundled market & report cache")}
        >
          {rebuilding ? t("重载中…", "Reloading…") : t("重载缓存", "Reload cache")}
        </button>
      </div>
    </div>
  );
}

/* 窗口切换 + 回测面板四大功能分栏（收益对比 / 策略沙盒 / 持币持房 / 数据审计） */
function WindowTabs() {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;
  const D = state.data;
  if (!D || !D.windows) return null;

  const dashTabs = [
    { id: "overview", zh: "收益与对比", en: "Performance & Mix" },
    { id: "sandbox", zh: "策略沙盒", en: "Strategy Sandbox" },
    ...(D.property ? [{ id: "property", zh: "持币 vs 持房", en: "Cash vs House" }] : []),
    { id: "audit", zh: "数据与审计", en: "Data & Audit" },
  ];

  const activeTab = dashTabs.some((tb) => tb.id === state.dashTab) ? state.dashTab : "overview";

  return (
    <div className="tabs-bar">
      <div className="tabs" role="tablist" aria-label={t("样本窗口", "Evaluation windows")}>
        {Object.keys(D.windows).map((k) => {
          const w = D.windows[k];
          return (
            <button
              key={k}
              type="button"
              role="tab"
              aria-selected={k === state.win}
              className={"tab" + (k === state.win ? " on" : "")}
              onClick={() => dispatch({ type: "setWin", win: k })}
            >
              <span>{i18n.nm(w)}</span>
              <span className="win">
                {w.start.slice(0, 4)}–{w.end.slice(0, 4)}
              </span>
            </button>
          );
        })}
      </div>

      <div className="dash-subnav" role="tablist" aria-label={t("分析视图", "Dashboard sections")}>
        {dashTabs.map((tb) => (
          <button
            key={tb.id}
            type="button"
            role="tab"
            aria-selected={activeTab === tb.id}
            className={"dash-subtab" + (activeTab === tb.id ? " on" : "")}
            onClick={() => dispatch({ type: "setDashTab", tab: tb.id })}
          >
            {t(tb.zh, tb.en)}
          </button>
        ))}
      </div>
    </div>
  );
}

function DashboardView() {
  const { state, i18n } = useApp();
  const D = state.data;
  const W = D && D.windows ? D.windows[state.win] : null;
  if (!W) return <div className="empty">no data</div>;
  const focus = W.strategies[state.focus] || Object.values(W.strategies)[0];

  const activeTab =
    state.dashTab === "property" && !D.property
      ? "overview"
      : ["overview", "sandbox", "property", "audit"].includes(state.dashTab)
        ? state.dashTab
        : "overview";

  return (
    <>
      <WindowTabs />
      {activeTab === "sandbox" ? (
        <SandboxPanel />
      ) : activeTab === "property" && D.property ? (
        <PropertyPanel />
      ) : activeTab === "audit" ? (
        <>
          <BugsPanel />
          <MethodPanel />
          {DataPanel() ? <DataPanel /> : null}
          <DataConfidence />
          {SelfCheckPanel() ? <SelfCheckPanel /> : null}
        </>
      ) : (
        <>
          <div className="note">
            <b>{state.lang === "zh" ? "口径说明：" : "Methodology note: "}</b>
            {i18n.nt(W)}
          </div>
          <KpiRow focus={focus} />
          <CurvePanel />
          <DrawdownPanel />
          <YearlyPanel />
          <StrategyTable />
          <AllocationPanel />
        </>
      )}
    </>
  );
}

export function App() {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;

  useEffect(() => {
    let cancelled = false;
    loadReport().then(({ data, offline, error }) => {
      if (cancelled) return;
      if (data) dispatch({ type: "setData", data, offline });
      else dispatch({ type: "setLoadError", error });
    });
    return () => {
      cancelled = true;
    };
  }, [dispatch]);

  useEffect(() => {
    document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  }, [state.lang]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", state.theme || "dark");
  }, [state.theme]);

  const onSandbox = () => {
    dispatch({ type: "setView", view: "dashboard" });
    dispatch({ type: "setDashTab", tab: "sandbox" });
    setTimeout(() => {
      const first = document.querySelector(".sb-asset input");
      if (first instanceof HTMLElement) first.focus();
    }, 80);
  };

  return (
    <div id="top">
      <TopBar onSandbox={onSandbox} />
      <WorkspaceBar />
      {state.loadError ? (
        <div className="panel">
          <div className="empty">
            {t("无法加载报告：", "Failed to load report: ")}
            {String(state.loadError.message || state.loadError)} —{" "}
            {t(
              "请确认后端服务正在运行并刷新页面",
              "Ensure the local server is running and reload",
            )}
          </div>
        </div>
      ) : !state.data ? (
        <div className="loading">{t("加载中…", "Loading…")}</div>
      ) : state.view === "ledger" ? (
        <LedgerView />
      ) : state.view === "import" ? (
        <ImportView />
      ) : state.view === "data" ? (
        <DataCenterView />
      ) : state.view === "settings" ? (
        <SettingsView />
      ) : (
        <DashboardView />
      )}
    </div>
  );
}

export default App;
