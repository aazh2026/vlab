/* 沙盒面板 —— 资产分类分组 + 滑块联动 + 账本持仓一键导入 + 主图叠加对比 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { pct, money, sgn, SB_PRESETS } from "../lib/format.js";
import { mapAssetsToSandboxWeights } from "../lib/ledgerToSandbox.js";
import * as api from "../api/client.js";
import {
  loadSandboxUniverse,
  probeBackend,
  runSandbox,
} from "../lib/sandboxClient.js";

const REBAL_OPTIONS = [
  ["monthly", "每月", "Monthly"],
  ["quarterly", "每季", "Quarterly"],
  ["yearly", "每年", "Yearly"],
  ["hold", "买入持有（仅一次）", "Buy & hold (once)"],
];

const PRESET_LABELS = {
  steve: ["Steve 配置", "Steve"],
  "60/40": ["60/40 股债", "60/40"],
  gold: ["黄金 30%", "Gold 30%"],
  cash: ["全现金", "All cash"],
};

const ASSET_GROUPS = [
  { id: "cash_bond", zh: "现金与利率债", en: "Cash & Bonds", classes: new Set(["cash", "bond"]) },
  { id: "cn_div", zh: "A股与红利指数", en: "China Equity & Dividend", classes: new Set(["cn_equity", "dividend", "index"]) },
  { id: "global_eq", zh: "海外权益", en: "Global Equities", classes: new Set(["us_equity"]) },
  { id: "cmdty_fx", zh: "商品与外汇", en: "Commodities & FX", classes: new Set(["gold", "metal", "fx"]) },
];

function groupOfClass(cls) {
  const c = String(cls || "").toLowerCase();
  const hit = ASSET_GROUPS.find((g) => g.classes.has(c));
  return hit ? hit.id : "cmdty_fx";
}

function weightObj(weights) {
  const out = {};
  for (const k in weights) {
    const v = parseFloat(weights[k]);
    if (isFinite(v) && v > 0) out[k] = v / 100;
  }
  return out;
}

function SbRow({ k, v, cls = "" }) {
  return (
    <div className="sb-row">
      <span className="k">{k}</span>
      <span className={"v " + (cls || "")}>{v}</span>
    </div>
  );
}

function WeightInput({ code, value, onChange }) {
  const ref = useRef(null);
  const cb = useRef(onChange);
  cb.current = onChange;
  useEffect(() => {
    const node = ref.current;
    if (!node) return undefined;
    const h = (e) => cb.current(code, e.target.value);
    node.addEventListener("input", h);
    return () => node.removeEventListener("input", h);
  }, [code]);
  return (
    <input
      ref={ref}
      type="number"
      step="1"
      min="0"
      max="100"
      placeholder="0"
      value={value}
      onChange={(e) => onChange(code, e.target.value)}
    />
  );
}

function NumberField({ value, onCommit, step = undefined, min = undefined, max = undefined, title = undefined }) {
  const [draft, setDraft] = useState(null);
  const shown = draft != null ? draft : value == null ? "" : String(value);
  const commit = () => {
    if (draft == null) return;
    onCommit(draft);
    setDraft(null);
  };
  return (
    <input
      type="number"
      step={step}
      min={min}
      max={max}
      title={title}
      value={shown}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit();
      }}
    />
  );
}

export function SandboxPanel() {
  const { state, dispatch, i18n } = useApp();
  const { t, nm, assetName } = i18n;
  const D = state.data;
  const sb = state.sb;
  const [presetName, setPresetName] = useState("");
  const [importNote, setImportNote] = useState(null);
  const [importing, setImporting] = useState(false);

  const doRun = useCallback(async () => {
    const s = state.sb;
    if (s.busy) return;
    const w = weightObj(s.weights);
    if (!Object.keys(w).length) {
      dispatch({
        type: "setSb",
        patch: {
          result: {
            error: t("请至少给一个资产设置权重", "Give at least one asset a weight"),
          },
        },
      });
      return;
    }
    dispatch({ type: "setSb", patch: { busy: true } });
    const req = {
      weights: w,
      window: s.win,
      rebal: s.rebal,
      cash0: s.cash0,
      split_ratio: 0.7,
      cash_apy: (s.cashApy || 0) / 100,
    };
    try {
      const { mode, result } = await runSandbox(req, t);
      const patch = { result, busy: false };
      if (mode) patch.mode = mode;
      dispatch({ type: "setSb", patch });
    } catch (e) {
      dispatch({
        type: "setSb",
        patch: { result: { error: String(e) }, busy: false },
      });
    }
  }, [state.sb, dispatch, t]);

  const runRef = useRef(doRun);
  runRef.current = doRun;

  const autoRan = useRef(false);
  useEffect(() => {
    if (!D) return undefined;
    let cancelled = false;
    (async () => {
      const alive = await probeBackend();
      const universe = await loadSandboxUniverse({ win: sb.win, fallback: D.universe });
      if (cancelled) return;
      dispatch({ type: "setSb", patch: { backendAlive: alive, universe } });
      if (!autoRan.current) {
        autoRan.current = true;
        runRef.current();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [D, sb.win, dispatch]);

  const onPreset = useCallback(
    (k) => {
      setImportNote(null);
      dispatch({ type: "setSb", patch: { weights: { ...SB_PRESETS[k] }, result: null } });
    },
    [dispatch],
  );
  const onWin = useCallback(
    (v) => {
      dispatch({ type: "setSb", patch: { win: v, universe: null, result: null } });
    },
    [dispatch],
  );
  const onRebal = useCallback(
    (v) => {
      dispatch({ type: "setSb", patch: { rebal: v, result: null } });
    },
    [dispatch],
  );
  const onCash0 = useCallback(
    (v) => {
      dispatch({ type: "setSb", patch: { cash0: parseFloat(v) || 1e6 } });
    },
    [dispatch],
  );
  const onCashApy = useCallback(
    (v) => {
      dispatch({ type: "setSb", patch: { cashApy: parseFloat(v) || 0 } });
    },
    [dispatch],
  );
  const onWeight = useCallback(
    (code, v) => {
      dispatch({
        type: "setSb",
        patch: { weights: { ...state.sb.weights, [code]: v }, result: null },
      });
    },
    [state.sb.weights, dispatch],
  );
  const onClear = useCallback(
    (code) => {
      const next = { ...state.sb.weights };
      delete next[code];
      dispatch({ type: "setSb", patch: { weights: next, result: null } });
    },
    [state.sb.weights, dispatch],
  );

  const onFillCash = () => {
    const curSum = Object.values(weightObj(sb.weights)).reduce((a, b) => a + b, 0) * 100;
    const rem = Math.max(0, Math.round(100 - curSum));
    if (rem <= 0) return;
    const prevCash = parseFloat(sb.weights.sh511990) || 0;
    dispatch({
      type: "setSb",
      patch: { weights: { ...sb.weights, sh511990: prevCash + rem }, result: null },
    });
  };

  const onClearAll = () => {
    setImportNote(null);
    dispatch({ type: "setSb", patch: { weights: {}, result: null } });
  };

  const onImportFromLedger = async () => {
    setImporting(true);
    setImportNote(null);
    try {
      const [hhRes, fxRes] = await Promise.all([
        api.listHouseholds(),
        api.getFxRates().catch(() => null),
      ]);
      const households = (hhRes && hhRes.households) || [];
      if (!households.length) {
        setImportNote({
          kind: "err",
          text: t("账本中暂无家庭，请先在「账本」中创建资产。", "No household found in ledger yet."),
        });
        return;
      }
      let activeId = (state.sb && state.sb.householdId) || null;
      if (!activeId) {
        try {
          activeId = window.localStorage.getItem("vlab.household.v1");
        } catch {
          activeId = null;
        }
      }
      const targetHh = households.find((h) => h.id === activeId) || households[0];
      const assetsRes = await api.listAssets(targetHh.id);
      const assets = (assetsRes && assetsRes.assets) || [];
      const knownCodes =
        (sb.universe || (D && D.universe) || []).map((u) => u && u.code).filter(Boolean);
      const { weights, mappedCount, exactCount, proxyCount } = mapAssetsToSandboxWeights(
        assets,
        {
          fxRates: (fxRes && fxRes.rates) || undefined,
          knownCodes,
        },
      );
      if (!mappedCount || !Object.keys(weights).length) {
        setImportNote({
          kind: "err",
          text: t(
            `家庭「${targetHh.name}」暂无已估值的资产可映射。`,
            `Household "${targetHh.name}" has no valued assets to map yet.`,
          ),
        });
        return;
      }
      dispatch({ type: "setSb", patch: { weights, result: null } });
      setImportNote({
        kind: "ok",
        text: t(
          `已从家庭「${targetHh.name}」导入 ${mappedCount} 项资产（${exactCount} 项按代码精确匹配，${proxyCount} 项按类别代理映射）。`,
          `Loaded ${mappedCount} asset(s) from "${targetHh.name}" (${exactCount} exact ticker match, ${proxyCount} type proxy).`,
        ),
      });
      setTimeout(() => runRef.current(), 30);
    } catch (e) {
      setImportNote({
        kind: "err",
        text: t("读取账本失败，请确认本地服务已启动。", "Could not load ledger assets."),
      });
    } finally {
      setImporting(false);
    }
  };

  const customPresets = state.customPresets || {};
  const onSavePreset = (e) => {
    e.preventDefault();
    const label = presetName.trim();
    if (!label) return;
    const cleanWeights = {};
    for (const [k, v] of Object.entries(sb.weights || {})) {
      const n = parseFloat(v);
      if (isFinite(n) && n > 0) cleanWeights[k] = n;
    }
    if (!Object.keys(cleanWeights).length) return;
    dispatch({
      type: "setCustomPresets",
      presets: { ...customPresets, [label]: cleanWeights },
    });
    setPresetName("");
  };
  const onLoadCustomPreset = (name) => {
    const w = customPresets[name];
    if (!w) return;
    dispatch({ type: "setSb", patch: { weights: { ...w }, result: null } });
  };
  const onDeleteCustomPreset = (name) => {
    const next = { ...customPresets };
    delete next[name];
    dispatch({ type: "setCustomPresets", presets: next });
  };

  if (!D || !D.windows) return null;

  const uni = sb.universe || D.universe || [];
  const byCode = {};
  uni.forEach((u) => {
    byCode[u.code] = u;
  });
  const codes = Object.keys(byCode).length
    ? Object.keys(byCode)
    : (D.universe || []).map((u) => u.code);

  const groupedCodes = ASSET_GROUPS.map((g) => ({
    ...g,
    items: codes.filter((c) => groupOfClass((byCode[c] || {}).class) === g.id),
  })).filter((g) => g.items.length > 0);

  const sum = Object.values(weightObj(sb.weights)).reduce((a, b) => a + b, 0);
  const over = sum > 1.0000001;
  const R = sb.result;

  return (
    <div className="panel" id="sandbox">
      <h2>
        {t("自定义策略沙盒", "Custom strategy sandbox")}
        <span className="en">
          {t("配权重 → 跑回测 → 校验样本内外衰减", "set weights → run → in-sample vs out-of-sample")}
        </span>
      </h2>
      <p className="cap">
        {t(
          "权重按百分比设置。不足 100% 的部分留在现金，不会被静默归一化；窗口起点尚未上市的标的同样保留为现金。",
          "Weights in percent. Anything below 100% stays in cash — never silently normalised. Assets not yet listed at window start also stay in cash.",
        )}
      </p>

      <div className="sb-grid">
        {/* ---------- 左：参数 + 权重 ---------- */}
        <div className="sb-left">
          <div className="sb-presets">
            {Object.keys(SB_PRESETS).map((k) => (
              <button key={k} type="button" className="ghost" onClick={() => onPreset(k)}>
                {PRESET_LABELS[k] ? t(PRESET_LABELS[k][0], PRESET_LABELS[k][1]) : k}
              </button>
            ))}
          </div>

          <div className="sb-quick-row">
            <button
              type="button"
              className="ghost"
              disabled={importing}
              onClick={onImportFromLedger}
              title={t("读取账本中当前家庭资产估值并映射为沙盒权重", "Map household ledger holdings into sandbox weights")}
            >
              {importing ? t("读取账本中…", "Loading…") : t("从家庭账本导入", "From household ledger")}
            </button>
            <button type="button" className="ghost" onClick={onFillCash}>
              {t("余下补齐现金", "Fill cash")}
            </button>
            <button type="button" className="ghost" onClick={onClearAll}>
              {t("全部清零", "Clear")}
            </button>
          </div>

          {importNote ? (
            <div className={"sb-msg " + (importNote.kind === "err" ? "err" : "ok")}>
              {importNote.text}
            </div>
          ) : null}

          {Object.keys(customPresets).length > 0 ? (
            <div className="sb-saved-row">
              {Object.keys(customPresets).map((name) => (
                <div className="sb-saved-item" key={name}>
                  <button
                    type="button"
                    onClick={() => onLoadCustomPreset(name)}
                    title={t("加载已保存配置", "Load saved preset")}
                  >
                    {name}
                  </button>
                  <button
                    type="button"
                    className="sb-del"
                    aria-label={t("删除配置", "Delete preset")}
                    onClick={() => onDeleteCustomPreset(name)}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          ) : null}

          <form className="sb-save-form" onSubmit={onSavePreset}>
            <input
              type="text"
              value={presetName}
              onChange={(e) => setPresetName(e.target.value)}
              placeholder={t("保存当前配置名称", "Preset name")}
            />
            <button type="submit" className="ghost" disabled={!presetName.trim()}>
              {t("保存", "Save")}
            </button>
          </form>

          <div className="sb-field">
            <label>{t("回测窗口", "Evaluation window")}</label>
            <select value={sb.win} onChange={(e) => onWin(e.target.value)}>
              {Object.keys(D.windows).map((k) => (
                <option key={k} value={k}>
                  {nm(D.windows[k])}
                </option>
              ))}
            </select>
          </div>

          <div className="sb-field">
            <label>{t("调仓频率", "Rebalance frequency")}</label>
            <select value={sb.rebal} onChange={(e) => onRebal(e.target.value)}>
              {REBAL_OPTIONS.map(([v, zh, en]) => (
                <option key={v} value={v}>
                  {t(zh, en)}
                </option>
              ))}
            </select>
          </div>

          <div className="grid2" style={{ gap: 10 }}>
            <div className="sb-field" style={{ marginBottom: 0 }}>
              <label>{t("初始资金", "Initial capital")}</label>
              <NumberField value={sb.cash0} onCommit={onCash0} />
            </div>
            <div className="sb-field" style={{ marginBottom: 0 }}>
              <label>{t("现金年化 (%)", "Idle cash (%)")}</label>
              <NumberField
                value={sb.cashApy}
                onCommit={onCashApy}
                step="0.1"
                min="0"
                max="20"
                title={t(
                  "默认 0%（保守口径）。设为 1.5 相当于假设闲置资金能拿到 1.5% 年化。",
                  "0% by default (conservative). 1.5 means idle cash earns 1.5%/yr.",
                )}
              />
            </div>
          </div>

          <div className="sb-assets">
            {groupedCodes.map((grp) => (
              <React.Fragment key={grp.id}>
                <div className="sb-group-head">{t(grp.zh, grp.en)}</div>
                {grp.items.map((code) => {
                  const u = byCode[code] || { name: code, class: "" };
                  const rawVal = sb.weights[code] != null ? sb.weights[code] : "";
                  const numVal = Math.max(0, Math.min(100, parseFloat(rawVal) || 0));
                  return (
                    <div className="sb-asset" key={code}>
                      <div className="nm">
                        <span>{assetName(u)}</span>
                        <small>{code}</small>
                        {u.listed_at_start === false ? (
                          <span className="na">{t("未上市", "not listed")}</span>
                        ) : null}
                      </div>
                      <WeightInput code={code} value={rawVal} onChange={onWeight} />
                      <button
                        type="button"
                        className="ghost"
                        style={{ padding: "4px 8px", fontSize: "12px", minHeight: "30px" }}
                        onClick={() => onClear(code)}
                        aria-label={t("清零", "Clear")}
                      >
                        ×
                      </button>
                      <input
                        type="range"
                        className="sb-range"
                        min="0"
                        max="100"
                        step="1"
                        value={numVal}
                        onChange={(e) => onWeight(code, e.target.value)}
                        aria-label={assetName(u)}
                      />
                    </div>
                  );
                })}
              </React.Fragment>
            ))}
          </div>

          <div className={"sb-total" + (over ? " warn" : "")}>
            <span>
              {t("已配置权重", "Configured")}
              {over
                ? t("（超过 100%，将被按比例缩放）", " (over 100% — will be scaled down)")
                : ""}
            </span>
            <span className="v" id="sb-total-v">
              {(sum * 100).toFixed(1)}%
            </span>
          </div>
          {sum < 0.9999999 ? (
            <div className="sb-msg">
              {t(
                `剩余 ${((1 - sum) * 100).toFixed(1)}% 留在现金（默认年化 0%）。`,
                `${((1 - sum) * 100).toFixed(1)}% stays in cash (0% APY default).`,
              )}
            </div>
          ) : null}

          <button className="sb-run" disabled={!!sb.busy} onClick={doRun}>
            {sb.busy ? t("回测中…", "Running…") : t("跑回测", "Run backtest")}
          </button>
        </div>

        {/* ---------- 右：结果 ---------- */}
        <div className="sb-out">
          {!R ? (
            <div className="empty">
              {t(
                "设置权重后点「跑回测」。结果会显示样本内与样本外两段。",
                "Set weights and hit Run. You'll get in-sample and out-of-sample.",
              )}
            </div>
          ) : null}

          {R && R.error ? <div className="sb-msg err">{R.error}</div> : null}

          {R && !R.error && R.not_listed && R.not_listed.length ? (
            <div className="sb-msg">
              {t(
                "以下标的在窗口起点尚未上市，其权重留在现金（未转嫁给其他资产）：" +
                  R.not_listed
                    .map((c) => assetName(byCode[c] || { name: c }))
                    .join("、"),
                "Not listed at window start — weight stays in cash, not redistributed: " +
                  R.not_listed
                    .map((c) => assetName(byCode[c] || { name: c }))
                    .join(", "),
              )}
            </div>
          ) : null}

          {R && !R.error && R.scaled_to_one ? (
            <div className="sb-msg">
              {t(
                "配置的权重之和超过 100%，已按比例缩放到 100%。",
                "Configured weights exceed 100% and were scaled to 100%.",
              )}
            </div>
          ) : null}

          {R && !R.error && sb.mode ? (
            <div className="sb-msg">
              {t(
                sb.mode === "backend"
                  ? "计算引擎：后端服务（Node.js）"
                  : "计算引擎：浏览器内（JavaScript，与后端逐位一致）",
                sb.mode === "backend"
                  ? "Engine: backend service (Node.js)"
                  : "Engine: in-browser (JavaScript — bit-identical to the backend)",
              )}
            </div>
          ) : null}

          {R && !R.error && R.metrics ? (
            <div className="sb-card">
              <div className="ttl">{t("全样本指标", "Full-sample metrics")}</div>
              <SbRow k={t("年化收益", "CAGR")} v={pct(R.metrics.cagr)} cls={sgn(R.metrics.cagr)} />
              <SbRow k={t("最大回撤", "Max drawdown")} v={pct(R.metrics.maxdd)} cls="neg" />
              <SbRow k="Sharpe" v={R.metrics.sharpe.toFixed(2)} cls={sgn(R.metrics.sharpe)} />
              <SbRow k="Sortino" v={R.metrics.sortino.toFixed(2)} cls={sgn(R.metrics.sortino)} />
              <SbRow k={t("总收益", "Total return")} v={pct(R.metrics.total)} cls={sgn(R.metrics.total)} />
              <SbRow k={t("年化波动", "Volatility")} v={pct(R.metrics.vol)} />
              <SbRow
                k={t("期末净值", "Final equity")}
                v={"¥" + money(R.curve.final_eq)}
              />
              <SbRow k={t("交易笔数", "Trades")} v={String(R.trade_count)} />
              <SbRow
                k={t("现金利率", "Cash rate")}
                v={R.cash_apy != null ? (R.cash_apy * 100).toFixed(2) + "%" : "—"}
              />
              {R.interest_earned != null ? (
                <SbRow
                  k={t("现金利息", "Interest earned")}
                  v={"¥" + money(R.interest_earned)}
                />
              ) : null}
              <SbRow
                k={t("区间", "Period")}
                v={R.metrics.start + " → " + R.metrics.end}
              />
            </div>
          ) : null}

          {R && !R.error && R.holdout ? (
            <div className="sb-ho">
              <HoldoutCard
                title={t(
                  "样本内（至 " + R.holdout.split_date + "）",
                  "In-sample (to " + R.holdout.split_date + ")",
                )}
                m={R.holdout.is}
                days={R.holdout.n_is}
                t={t}
              />
              <HoldoutCard
                title={t(
                  "样本外（自 " + R.holdout.split_date + "）",
                  "Out-of-sample (from " + R.holdout.split_date + ")",
                )}
                m={R.holdout.oos}
                days={R.holdout.n_oos}
                t={t}
              />
            </div>
          ) : null}

          {R && !R.error && R.holdout ? (
            <div className="sb-card">
              <div className="ttl">{t("样本外衰减", "Out-of-sample degradation")}</div>
              {(() => {
                const d = R.holdout.degradation || {};
                return (
                  <>
                    <SbRow
                      k={t("年化变化", "CAGR change")}
                      v={
                        d.cagr != null
                          ? (d.cagr > 0 ? "+" : "") + (d.cagr * 100).toFixed(2) + " pp"
                          : "—"
                      }
                      cls={sgn(d.cagr)}
                    />
                    <SbRow
                      k={t("夏普变化", "Sharpe change")}
                      v={
                        d.sharpe != null
                          ? (d.sharpe > 0 ? "+" : "") + d.sharpe.toFixed(3)
                          : "—"
                      }
                      cls={sgn(d.sharpe)}
                    />
                    <SbRow
                      k={t("回撤变化", "Max DD change")}
                      v={
                        d.maxdd != null
                          ? (d.maxdd > 0 ? "+" : "") + (d.maxdd * 100).toFixed(2) + " pp"
                          : "—"
                      }
                      cls={sgn(d.maxdd)}
                    />
                  </>
                );
              })()}
            </div>
          ) : null}

          {R && !R.error && R.curve && R.curve.dates && R.curve.dates.length ? (
            <div className="sb-card">
              <div className="sb-card-head">
                <div className="ttl">{t("净值与回撤", "Equity & drawdown")}</div>
                <button
                  type="button"
                  className={sb.overlayOnMain ? "on" : "ghost"}
                  onClick={() => {
                    const nextOverlay = !sb.overlayOnMain;
                    if (nextOverlay && sb.win !== state.win) {
                      dispatch({ type: "setWin", win: sb.win });
                    }
                    dispatch({ type: "setSb", patch: { overlayOnMain: nextOverlay } });
                  }}
                >
                  {sb.overlayOnMain
                    ? t("已叠加到主图 ✓", "Pinned to main chart ✓")
                    : t("叠加到主图对比", "Overlay on main chart")}
                </button>
              </div>
              <ChartFrame
                height={250}
                xs={R.curve.dates.map((_, i) => i)}
                ys={R.curve.eq.map((v) => Math.log(Math.max(v, 1)))}
                yFmt={(v) => (Math.exp(v) / 1e6).toFixed(2) + "M"}
                xLabels={R.curve.dates}
                renderTooltip={(idx) => (
                  <>
                    <div className="chart-tooltip-date">{R.curve.dates[idx] || ""}</div>
                    <div className="chart-tooltip-row">
                      <span style={{ color: "var(--acc)" }}>{t("净值", "Equity")}</span>
                      <span>{(R.curve.eq[idx] / 1e6).toFixed(2)}M</span>
                    </div>
                  </>
                )}
              >
                {({ X, Y, hoverIdx }) => (
                  <>
                    <polyline
                      points={R.curve.eq
                        .map((v, i) => `${X(i)},${Y(Math.log(Math.max(v, 1)))}`)
                        .join(" ")}
                      fill="none"
                      stroke="var(--acc)"
                      strokeWidth={2.2}
                      strokeLinejoin="round"
                      strokeLinecap="round"
                    />
                    {hoverIdx != null ? (
                      <circle
                        cx={X(hoverIdx)}
                        cy={Y(Math.log(Math.max(R.curve.eq[hoverIdx], 1)))}
                        r={3.5}
                        fill="var(--acc)"
                        stroke="var(--panel)"
                        strokeWidth={1.2}
                      />
                    ) : null}
                  </>
                )}
              </ChartFrame>
              <ChartFrame
                height={150}
                xs={R.curve.dates.map((_, i) => i)}
                ys={R.curve.dd.v}
                yFmt={(v) => (v * 100).toFixed(0) + "%"}
                xLabels={R.curve.dates}
                renderTooltip={(idx) => (
                  <>
                    <div className="chart-tooltip-date">{R.curve.dates[idx] || ""}</div>
                    <div className="chart-tooltip-row">
                      <span style={{ color: "var(--dn)" }}>{t("回撤", "Drawdown")}</span>
                      <span>{pct(R.curve.dd.v[idx])}</span>
                    </div>
                  </>
                )}
              >
                {({ X, Y, hoverIdx }) => (
                  <>
                    <polyline
                      points={R.curve.dd.v.map((v, i) => `${X(i)},${Y(v)}`).join(" ")}
                      fill="none"
                      stroke="var(--dn)"
                      strokeWidth={1.8}
                      strokeLinejoin="round"
                      strokeLinecap="round"
                    />
                    {hoverIdx != null ? (
                      <circle
                        cx={X(hoverIdx)}
                        cy={Y(R.curve.dd.v[hoverIdx])}
                        r={3.5}
                        fill="var(--dn)"
                        stroke="var(--panel)"
                        strokeWidth={1.2}
                      />
                    ) : null}
                  </>
                )}
              </ChartFrame>
              <div className="sb-legend">
                <span>
                  <i style={{ background: "var(--acc)" }} />
                  {t("净值（对数轴）", "Equity (log)")}
                </span>
                <span>
                  <i style={{ background: "var(--dn)" }} />
                  {t("回撤", "Drawdown")}
                </span>
              </div>
            </div>
          ) : null}

          {R && !R.error ? (
            <div className="sb-msg">
              {t(
                "以上均为历史回测，不预示未来收益，不构成投资建议。样本外表现只说明这份配置在历史上没被参数搜索污染过，不代表未来有效。",
                "All results are historical backtests. Past performance does not predict future returns, and nothing here is investment advice.",
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function HoldoutCard({ title, m, days, t }) {
  return (
    <div className="sb-card">
      <div className="ttl">{title}</div>
      {!m || (!m.cagr && m.cagr !== 0) ? (
        <div className="sb-row">—</div>
      ) : (
        <>
          <SbRow k={t("年化", "CAGR")} v={pct(m.cagr)} cls={sgn(m.cagr)} />
          <SbRow k={t("最大回撤", "Max DD")} v={pct(m.maxdd)} cls="neg" />
          <SbRow k="Sharpe" v={(m.sharpe || 0).toFixed(2)} cls={sgn(m.sharpe)} />
          <SbRow k={t("交易日", "Trading days")} v={String(days || 0)} />
        </>
      )}
    </div>
  );
}

export default SandboxPanel;
