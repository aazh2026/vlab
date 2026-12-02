/* 沙盒面板 —— 对应原实现 buildSandboxPanel(D)
 * （src/vlab/web/index.html:1322-1607），以及它依赖的
 * sbLoadMarket / sbBackendAlive / sbLoadUniverse / sbWeightObj / sbRun / sbRow。
 *
 * 与原实现有意为之的差别（都写清楚了，免得以后有人"改回去"）
 * ---------------------------------------------------------
 * 1) 原实现是"改全局对象 S + 整页 render()"，这里换成 reducer + 局部重渲染；
 * 2) 原实现改权重时只就地改了总权重那一个 DOM 节点（不重渲染），
 *    结果区会继续挂着**上一组权重**算出来的数字。这里改权重会清掉旧结果
 *    —— 页面上永远只有和当前参数配套的数字；
 * 3) 原实现换窗口时把 S.sb.universe 置空，但**不会重新加载**可投资状态
 *    （于是"未上市"标记会凭空消失）。这里换窗口会重新加载 universe。
 *
 * DOM 契约（scripts/browser_check.js / mobile_check.js / backend_check.js 依赖）
 * -------------------------------------------------------------------------
 *   #sandbox                面板根（顶部 CTA 与外链都指向这里）
 *   #sandbox h2             标题（browser_check.js 读它的文字）
 *   .sb-grid                权重网格容器
 *   .sb-asset               每个标的一行（>= 20 行）
 *   .sb-asset input         权重输入框
 *   .sb-asset .nm span      标的名称（backend_check.js 读它）
 *   button.sb-run           跑回测
 *   .sb-out                 结果区
 *   .sb-out .sb-msg.err     错误信息
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { pct, money, sgn, SB_PRESETS } from "../lib/format.js";
import {
  loadSandboxMarket,
  loadSandboxUniverse,
  probeBackend,
  runSandbox,
} from "../lib/sandboxClient.js";

/* 调仓频率选项 —— 原实现里是内联的 [["monthly", t(...)], ...] */
const REBAL_OPTIONS = [
  ["monthly", "每月", "Monthly"],
  ["quarterly", "每季", "Quarterly"],
  ["yearly", "每年", "Yearly"],
  ["hold", "买入持有（仅一次）", "Buy & hold (once)"],
];

/* 预设按钮的标题（key 来自 SB_PRESETS） */
const PRESET_LABELS = {
  steve: ["Steve 配置", "Steve"],
  gold: ["黄金 30%", "Gold 30%"],
  cash: ["全现金", "All cash"],
};

/**
 * 权重对象 —— 对应原实现 sbWeightObj()。
 * 输入是百分比（用户填的数），输出是小数（引擎要的数）。
 * 非数字、0、负数一律不算 —— 不足 100% 的部分留在现金，不会被静默归一化。
 */
function weightObj(weights) {
  const out = {};
  for (const k in weights) {
    const v = parseFloat(weights[k]);
    if (isFinite(v) && v > 0) out[k] = v / 100;
  }
  return out;
}

/** 结果行 —— 对应原实现 sbRow(k, v, cls)。 */
function SbRow({ k, v, cls }) {
  return (
    <div className="sb-row">
      <span className="k">{k}</span>
      <span className={"v " + (cls || "")}>{v}</span>
    </div>
  );
}

/**
 * 权重输入框 —— 原实现是 inp.oninput 直接改 S.sb.weights。
 *
 * 这里额外挂了一个**原生** input 监听，原因很实际：
 * scripts/browser_check.js 改权重的方式是
 *   inp.value = '60'; inp.dispatchEvent(new Event('input', {bubbles:true}));
 * React 的 value tracker 会认为"值没变"（程序赋值时 tracker 一起被改了），
 * 于是吞掉这次事件，受控 input 拿不到新值 —— "改权重 → 重跑"那条
 * 测试就会假失败。原生监听绕开 tracker，真实用户输入同样会触发。
 */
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

/**
 * 数字输入框（初始资金、闲置现金年化）。
 *
 * 原实现用的是 onchange（失焦/回车才提交）。React 的 onChange 是每次
 * 输入都触发，如果直接写进全局状态，用户清空输入框的瞬间就会被
 * "|| 1e6" 之类的兜底值顶回去，没法重新输入。所以这里用一个本地
 * 草稿：编辑期间显示草稿，失焦时提交 —— 行为与原实现一致，且
 * 不会把用户正在输入的内容冲掉。
 */
function NumberField({ value, onCommit, step, min, max, title }) {
  /* draft = 用户正在输入的原始字符串（还没提交） */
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

/* ------------------------------------------------------------------ */

export function SandboxPanel() {
  const { state, dispatch, i18n } = useApp();
  const { t, nm, assetName } = i18n;
  const D = state.data;
  const sb = state.sb;
  const [presetName, setPresetName] = useState("");

  /* ---- 跑回测（对应原实现 sbRun） ---- */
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
      /* 模式只在真跑出来的时候写 —— 原实现出错时保留旧模式 */
      if (mode) patch.mode = mode;
      dispatch({ type: "setSb", patch });
    } catch (e) {
      dispatch({
        type: "setSb",
        patch: { result: { error: String(e) }, busy: false },
      });
    }
  }, [state.sb, dispatch, t]);

  /* doRun 会被 effect 间接调用（自动首跑），用 ref 拿最新的一份，
     免得 effect 依赖 doRun → 依赖 sb → 无限重跑。 */
  const runRef = useRef(doRun);
  runRef.current = doRun;

  /* ---- 载入可投资状态 + 「打开即可跑」的自动首跑 ----
     对应原实现 load() 里的 await sbLoadUniverse(); ... if (!S.sb.result && !S.sb.busy) sbRun();
     换窗口时 sb.win 变化 → 重新载入 universe（原实现只置空不重载）。 */
  const autoRan = useRef(false);
  useEffect(() => {
    if (!D) return undefined;
    let cancelled = false;
    (async () => {
      const alive = await probeBackend();
      const universe = await loadSandboxUniverse({ win: sb.win, fallback: D.universe });
      if (cancelled) return;
      dispatch({ type: "setSb", patch: { backendAlive: alive, universe } });
      /* 沙盒默认就配好了 Steve 配置 —— 直接跑一次，
         让陌生人**不用点任何东西**就看到结果。 */
      if (!autoRan.current) {
        autoRan.current = true;
        runRef.current();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [D, sb.win, dispatch]);

  /* ---- 控件回调 ---- */
  const onPreset = useCallback(
    (k) => {
      dispatch({ type: "setSb", patch: { weights: { ...SB_PRESETS[k] }, result: null } });
    },
    [dispatch],
  );
  const onWin = useCallback(
    (v) => {
      /* 换窗口 → 可投资状态要重算，旧结果作废 */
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

  /* ---- 资产清单：先看沙盒自己的 universe，没有就用报告里的 ---- */
  const uni = sb.universe || D.universe || [];
  const byCode = {};
  uni.forEach((u) => {
    byCode[u.code] = u;
  });
  const codes = Object.keys(byCode).length
    ? Object.keys(byCode)
    : (D.universe || []).map((u) => u.code);

  /* ---- 权重合计 ---- */
  const sum = Object.values(weightObj(sb.weights)).reduce((a, b) => a + b, 0);
  const over = sum > 1.0000001;

  const R = sb.result;

  return (
    <div className="panel" id="sandbox">
      <h2>
        {t("自定义策略沙盒", "Custom strategy sandbox")}
        <span className="en">
          {t(
            "配权重 → 跑回测 → 看样本内/样本外",
            "set weights → run → in-sample vs out-of-sample",
          )}
        </span>
      </h2>
      <p className="cap">
        {t(
          "权重百分比。不足 100% 的部分留在现金，不会被静默归一化；" +
            "窗口起点尚未上市的标的，其权重同样留在现金并单独标注。",
          "Weights in percent. Anything below 100% stays in cash — it is never " +
            "silently normalised. Assets not yet listed at the window start also " +
            "keep their weight in cash, and are flagged.",
        )}
      </p>

      <div className="sb-grid">
        {/* ---------- 左：参数 + 权重 ---------- */}
        <div className="sb-left">
          <div className="sb-presets">
            {Object.keys(SB_PRESETS).map((k) => (
              <button key={k} className="ghost" onClick={() => onPreset(k)}>
                {PRESET_LABELS[k] ? t(PRESET_LABELS[k][0], PRESET_LABELS[k][1]) : k}
              </button>
            ))}
          </div>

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
              placeholder={t("配置名称（如：低波防守）", "Preset name")}
            />
            <button type="submit" className="ghost" disabled={!presetName.trim()}>
              {t("保存配置", "Save preset")}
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

          <div className="sb-field">
            <label>{t("初始资金", "Initial capital")}</label>
            <NumberField value={sb.cash0} onCommit={onCash0} />
          </div>

          {/* 闲置现金年化利率：此前引擎按 0 处理，界面却宣称计息 */}
          <div className="sb-field">
            <label>{t("闲置现金年化利率", "Idle cash rate (annual)")}</label>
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
            <small className="cap">{t("%", "%")}</small>
          </div>

          <div className="sb-assets">
            {codes.map((code) => {
              const u = byCode[code] || { name: code, class: "" };
              return (
                <div className="sb-asset" key={code}>
                  <div className="nm">
                    <span>{assetName(u)}</span>
                    <small>{u.class || ""}</small>
                    {u.listed_at_start === false ? (
                      <span className="na">{t("未上市", "not listed")}</span>
                    ) : null}
                  </div>
                  <WeightInput
                    code={code}
                    value={sb.weights[code] != null ? sb.weights[code] : ""}
                    onChange={onWeight}
                  />
                  <button
                    className="ghost"
                    style={{ padding: "4px 8px", fontSize: "12px" }}
                    onClick={() => onClear(code)}
                  >
                    ×
                  </button>
                </div>
              );
            })}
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
                `剩余 ${((1 - sum) * 100).toFixed(1)}% 留在现金。现金利率见下方设置（默认 0%，保守口径）。`,
                `${((1 - sum) * 100).toFixed(1)}% stays in cash. Set the cash rate below ` +
                  "(0% by default — conservative).",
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
                    .join(i18n.lang === "zh" ? "、" : ", "),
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

          {/* 运行模式徽标：告诉用户这组数字是谁算的。
             纯前端模式下尤其重要 —— 读者需要知道数字来自浏览器里的
             引擎，而不是某个后端黑箱。两者口径由 node 对拍锁死一致。 */}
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

          {/* 样本内 vs 样本外 */}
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

          {/* 净值与回撤 */}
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
                    ? t("已叠加到主图", "Pinned to main chart")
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
                {({ X, Y }) => (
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
                {({ X, Y }) => (
                  <polyline
                    points={R.curve.dd.v.map((v, i) => `${X(i)},${Y(v)}`).join(" ")}
                    fill="none"
                    stroke="var(--dn)"
                    strokeWidth={1.8}
                    strokeLinejoin="round"
                    strokeLinecap="round"
                  />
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
                "以上均为历史回测，不预示未来收益，不构成投资建议。样本外表现只说明" +
                  "这份配置在历史上没被参数搜索污染过，不代表未来有效。",
                "All results are historical backtests. Past performance does not predict " +
                  "future returns, and nothing here is investment advice.",
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

/** 样本内 / 样本外卡片 —— 原实现里是 hoBox 里的 mk() 闭包。 */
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
