/* 应用外壳 —— 视图路由 + 页头 + 加载态。
 *
 * 页面结构与老页面一一对应（老页面的 DOM 契约是 E2E 脚本的依赖）：
 *   页头（按钮 id 不能变）→ 视图导航 → 窗口 tabs → 口径说明 → 面板们
 *
 * 视图
 * ----
 * dashboard  回测面板（老页面的全部内容）
 * ledger     账本（Phase 6 新增）
 * import     导入中心（Phase 6 新增）
 * data       数据中心（Phase 6 新增）
 * settings   设置（Phase 6 新增）
 */
import React, { useEffect, useState } from "react";
import { useApp } from "./state.jsx";
import { loadReport } from "./lib/loadReport.js";
import { VIEWS } from "./state.jsx";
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

/* 页头 —— 按钮的 id 是 E2E 契约，不能改。
 * 三个按钮各干什么：
 *   btn-sandbox  滚到沙盒并聚焦第一个权重输入框
 *   btn-lang     中/英切换
 *   btn-rebuild  重新抓数据（只在有后端时显示）
 */
function Header() {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;
  const [rebuilding, setRebuilding] = useState(false);
  const [backendAlive, setBackendAlive] = useState(null);

  useEffect(() => {
    /* 「重建数据」只在**有后端**时有意义：静态站上 POST 必然 404，
     * 留一个骗人的按钮在那比没有更糟。 */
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
      /* 后端不在就不管 —— 按钮本来就不该出现 */
    }
    setTimeout(() => {
      setRebuilding(false);
      window.location.reload();
    }, 3000);
  };

  const onSandbox = () => {
    dispatch({ type: "setView", view: "dashboard" });
    /* 等 React 把沙盒画出来再滚过去 */
    setTimeout(() => {
      const g = document.querySelector(".sb-grid");
      if (g) {
        g.scrollIntoView({ behavior: "smooth", block: "center" });
        const first = document.querySelector(".sb-asset input");
        if (first) setTimeout(() => first.focus(), 400);
      }
    }, 60);
  };

  return (
    <header>
      <div className="hd-row">
        <div>
          <h1>
            📊 vlab{" "}
            <span className="tag">
              {t("资产配置回测实验室", "Portfolio Backtesting Lab")}
            </span>
          </h1>
          <p className="sub">
            {t(
              "本地优先 · Python 侧零第三方运行时依赖",
              "Local-first · Zero third-party runtime deps on the Python side",
            )}
            <br />
            {t(
              "双窗口诚实口径 · 每个历史缺陷都有回归测试钉死 · 全部数字可复现",
              "Two honest evaluation windows · Every historical bug pinned by a regression test.",
            )}
          </p>
        </div>
        <div className="hd-actions">
          <button id="btn-sandbox" className="cta" onClick={onSandbox}>
            🧪 {t("试一试你自己的配置", "Try your own")}
          </button>
          <button
            id="btn-lang"
            className="ghost"
            title={state.lang === "zh" ? "切换到英文" : "Switch to Chinese"}
            onClick={() =>
              dispatch({ type: "setLang", lang: state.lang === "zh" ? "en" : "zh" })
            }
          >
            {/* 文案用 ISO 语言码而不是「中」——
                React 的根节点只有一个（#app），页头因此被渲染进 #app 内部；
                旧页面的页头在 #app 之外，那个「中」字从来没进过
                EN 模式的 CJK 守卫。现在它进了，就必须换成语言码。 */}
            {state.lang === "zh" ? "EN" : "ZH"}
          </button>
          {/* 「重建数据」按钮**始终存在**，没有后端时用 hidden 藏起来 ——
              E2E 契约是「按钮在，但不可点」，不是「按钮消失」：
              元素消失会让脚本分不清"藏了"和"根本没渲染"。
              静态站上 POST api/rebuild 必然 404，留一个骗人的按钮比没有更糟。 */}
          <button
            id="btn-rebuild"
            onClick={onRebuild}
            disabled={rebuilding || !backendAlive}
            hidden={!backendAlive}
          >
            {rebuilding
              ? t("重建中…", "Rebuilding…")
              : t("重建数据 Rebuild", "Rebuild data")}
          </button>
        </div>
      </div>
    </header>
  );
}

function ViewNav() {
  const { state, dispatch, i18n } = useApp();
  const { t } = i18n;
  return (
    <div className="viewnav">
      {VIEWS.map((v) => (
        <button
          key={v.id}
          className={state.view === v.id ? "on" : ""}
          onClick={() => dispatch({ type: "setView", view: v.id })}
        >
          {t(v.zh, v.en)}
        </button>
      ))}
    </div>
  );
}

/* 窗口 tabs（样本内 A / 样本外 B）—— 属于回测面板，不跟着视图切换。 */
function WindowTabs() {
  const { state, dispatch, i18n } = useApp();
  const D = state.data;
  if (!D || !D.windows) return null;
  return (
    <div className="tabs">
      {Object.keys(D.windows).map((k) => {
        const w = D.windows[k];
        return (
          <div
            key={k}
            className={"tab" + (k === state.win ? " on" : "")}
            onClick={() => dispatch({ type: "setWin", win: k })}
          >
            {k === state.win ? "● " : ""}
            {i18n.nm(w)}
            <span className="win">
              {w.start.slice(0, 4)}–{w.end.slice(0, 4)}
            </span>
          </div>
        );
      })}
    </div>
  );
}

function DashboardView() {
  const { state, i18n } = useApp();
  const D = state.data;
  const W = D && D.windows ? D.windows[state.win] : null;
  if (!W) return <div className="empty">no data</div>;
  const focus = W.strategies[state.focus] || Object.values(W.strategies)[0];

  return (
    <>
      <WindowTabs />
      <div className="note">
        <b>{state.lang === "zh" ? "口径说明：" : "Methodology note: "}</b>
        {i18n.nt(W)}
      </div>
      <KpiRow focus={focus} />
      <CurvePanel />
      <DrawdownPanel />
      <YearlyPanel focus={focus} />
      <StrategyTable />
      <AllocationPanel />
      <BugsPanel />
      <MethodPanel />
      {DataPanel() ? <DataPanel /> : null}
      <DataConfidence />
      {SelfCheckPanel() ? <SelfCheckPanel /> : null}
      {D.property ? <PropertyPanel /> : null}
      <SandboxPanel />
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

  /* 语言切换要同步 document 的 lang 属性 —— 屏幕阅读器读的是它 */
  useEffect(() => {
    document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  }, [state.lang]);

  return (
    <>
      <Header />
      <ViewNav />
      {state.loadError ? (
        <div className="panel">
          <div className="empty">
            {t("无法加载报告 / Failed to load report: ", "Failed to load report: ")}
            {String(state.loadError.message || state.loadError)} —{" "}
            {t(
              "请先运行 python3 -m vlab report，或用 python3 -m vlab serve 打开",
              "run `python3 -m vlab report` first, or open it with `python3 -m vlab serve`",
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
    </>
  );
}

export default App;
