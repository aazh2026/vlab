/* 回撤曲线面板 —— 支持区间缩放、图例同步显隐、悬停锚点 + 全序列读数 + Top5 回撤区间表 */
import React, { useEffect, useState } from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { CORE, colorOf, pct, sgn } from "../lib/format.js";

function computePresetRange(totalLen, preset) {
  if (!totalLen || preset === "all") return [0, Math.max(0, totalLen - 1)];
  const days = preset === "1y" ? 252 : preset === "3y" ? 756 : 1260;
  return [Math.max(0, totalLen - 1 - days), totalLen - 1];
}

export function DrawdownPanel() {
  const { state, dispatch, i18n } = useApp();
  const { t, nm } = i18n;
  const D = state.data;
  const W = D && D.windows ? D.windows[state.win] : null;

  const [rangePreset, setRangePreset] = useState("all");
  const [customRange, setCustomRange] = useState(null);

  useEffect(() => {
    setRangePreset("all");
    setCustomRange(null);
  }, [state.win]);

  if (!W) return null;

  const entries = Object.entries(W.strategies || {});
  const hidden = state.hidden;
  const active = entries.filter(([k]) => !hidden.has(k));

  const sb = state.sb;
  const sbOverlay =
    sb &&
    sb.overlayOnMain &&
    sb.win === state.win &&
    sb.result &&
    !sb.result.error &&
    sb.result.curve &&
    sb.result.curve.dd &&
    Array.isArray(sb.result.curve.dates) &&
    Array.isArray(sb.result.curve.dd.v)
      ? sb.result.curve
      : null;

  const firstDD = active.length ? active[0][1].dd : null;
  const fullDates = firstDD ? firstDD.dates : sbOverlay ? sbOverlay.dates : [];
  const totalLen = fullDates.length;

  const [startIdx, endIdx] = customRange
    ? [
        Math.max(0, Math.min(totalLen - 1, customRange[0])),
        Math.max(0, Math.min(totalLen - 1, customRange[1])),
      ]
    : computePresetRange(totalLen, rangePreset);

  const sliceLen = Math.max(0, endIdx - startIdx + 1);
  const dates = fullDates.slice(startIdx, endIdx + 1);
  const xs = dates.map((_, i) => i);
  const isZoomed = totalLen > 0 && (startIdx > 0 || endIdx < totalLen - 1);

  const sbDateMap = {};
  if (sbOverlay) {
    sbOverlay.dates.forEach((d, i) => {
      sbDateMap[d] = sbOverlay.dd.v[i];
    });
  }
  const sbFullAligned = sbOverlay ? fullDates.map((d) => sbDateMap[d] ?? null) : null;
  const sbSlice = sbFullAligned ? sbFullAligned.slice(startIdx, endIdx + 1) : null;

  const all = [];
  active.forEach(([, s]) => s.dd.v.slice(startIdx, endIdx + 1).forEach((v) => all.push(v)));
  if (sbSlice) {
    sbSlice.forEach((v) => {
      if (v != null) all.push(v);
    });
  }

  const focus = W.strategies ? W.strategies[state.focus] : null;
  const periods = focus && focus.dd_periods ? focus.dd_periods : [];

  return (
    <div className="panel" id="drawdown">
      <div className="panel-head">
        <h2>
          {t("回撤曲线", "Drawdown")}
          <span className="en">{t("相对历史峰值 · 越平越好", "peak-to-trough relative to high")}</span>
        </h2>
        <div className="chart-controls">
          <div className="chart-range-group" role="group" aria-label={t("时间区间", "Time range")}>
            {[
              ["all", t("全部", "All")],
              ["5y", "5Y"],
              ["3y", "3Y"],
              ["1y", "1Y"],
            ].map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={"chart-range-btn" + (!customRange && rangePreset === id ? " on" : "")}
                onClick={() => {
                  setCustomRange(null);
                  setRangePreset(id);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          {isZoomed ? (
            <button
              type="button"
              className="chart-range-btn on"
              onClick={() => {
                setCustomRange(null);
                setRangePreset("all");
              }}
            >
              {t("重置缩放", "Reset zoom")}
            </button>
          ) : null}
        </div>
      </div>

      <p className="cap">
        {t(
          "纵轴为相对历史最高净值的回撤百分比，支持按住左键拖拽放大观察局部危机。",
          "Drawdown from running peak. Drag across the chart to inspect specific stress periods.",
        )}
      </p>

      <div className="legend">
        {entries.map(([k, s]) => {
          const isCore = CORE.has(k);
          const c = colorOf(k, entries);
          return (
            <div
              key={k}
              className={"lg" + (isCore ? " core" : "") + (hidden.has(k) ? " off" : "")}
              onClick={() => dispatch({ type: "toggleHidden", key: k })}
            >
              <span className="sw" style={{ background: c, color: c }} />
              <span>{nm(s)}</span>
            </div>
          );
        })}
        {sbOverlay ? (
          <div
            className="lg core"
            title={t("点击关闭主图叠加", "Click to remove sandbox overlay")}
            onClick={() => dispatch({ type: "setSb", patch: { overlayOnMain: false } })}
          >
            <span className="sw dash" style={{ color: "var(--warn)" }} />
            <span>{t("沙盒（自定义）", "Sandbox (custom)")}</span>
          </div>
        ) : null}
      </div>

      <div>
        {!active.length && !sbOverlay ? (
          <div className="empty">{t("所有策略均已隐藏", "All strategies hidden")}</div>
        ) : (
          <ChartFrame
            height={260}
            xs={xs}
            ys={all}
            yFmt={(v) => (v * 100).toFixed(0) + "%"}
            xLabels={dates}
            enableBrush={sliceLen > 10}
            onBrush={(lo, hi) => {
              setCustomRange([startIdx + lo, startIdx + hi]);
              setRangePreset("custom");
            }}
            renderTooltip={(idx) => {
              const rows = active
                .map(([k, s]) => {
                  const arr = s.dd && s.dd.v ? s.dd.v.slice(startIdx, endIdx + 1) : null;
                  return {
                    k,
                    name: nm(s),
                    c: colorOf(k, entries),
                    v: arr ? arr[idx] : null,
                  };
                })
                .filter((r) => r.v != null);
              if (sbSlice && sbSlice[idx] != null) {
                rows.push({
                  k: "__sb__",
                  name: t("沙盒（自定义）", "Sandbox (custom)"),
                  c: "var(--warn)",
                  v: sbSlice[idx],
                });
              }
              rows.sort((a, b) => b.v - a.v);
              return (
                <>
                  <div className="chart-tooltip-date">{dates[idx] || ""}</div>
                  {rows.map((r) => (
                    <div className="chart-tooltip-row" key={r.k}>
                      <span style={{ color: r.c }}>{r.name}</span>
                      <span>{pct(r.v)}</span>
                    </div>
                  ))}
                </>
              );
            }}
          >
            {({ X, Y, hoverIdx }) => {
              const sbPts = sbSlice
                ? sbSlice
                    .map((v, i) => (v != null ? `${X(i)},${Y(v)}` : null))
                    .filter(Boolean)
                    .join(" ")
                : "";
              const sbHv = sbSlice && hoverIdx != null ? sbSlice[hoverIdx] : null;
              return (
                <>
                  {active.map(([k, s]) => {
                    const c = colorOf(k, entries);
                    const sliced = s.dd.v.slice(startIdx, endIdx + 1);
                    const pts = sliced.map((v, i) => X(i) + "," + Y(v)).join(" ");
                    const isCore = CORE.has(k);
                    const hv = hoverIdx != null ? sliced[hoverIdx] : null;
                    return (
                      <React.Fragment key={k}>
                        <polyline
                          points={pts}
                          fill="none"
                          stroke={c}
                          strokeWidth={isCore ? 2.2 : 1.15}
                          strokeOpacity={isCore ? 1 : 0.58}
                        />
                        {hv != null ? (
                          <circle
                            cx={X(hoverIdx)}
                            cy={Y(hv)}
                            r={isCore ? 3.5 : 2.5}
                            fill={c}
                            stroke="var(--panel)"
                            strokeWidth={1.2}
                          />
                        ) : null}
                      </React.Fragment>
                    );
                  })}
                  {sbPts ? (
                    <>
                      <polyline
                        key="__sb__"
                        points={sbPts}
                        fill="none"
                        stroke="var(--warn)"
                        strokeWidth={2.2}
                        strokeDasharray="6 4"
                      />
                      {sbHv != null ? (
                        <circle
                          cx={X(hoverIdx)}
                          cy={Y(sbHv)}
                          r={3.5}
                          fill="var(--warn)"
                          stroke="var(--panel)"
                          strokeWidth={1.2}
                        />
                      ) : null}
                    </>
                  ) : null}
                </>
              );
            }}
          </ChartFrame>
        )}
      </div>

      {periods.length ? (
        <>
          <div className="cap" style={{ marginTop: 14 }}>
            {t("最大回撤区间 Top5 · ", "Top 5 drawdown episodes · ")}
            {nm(focus)}
          </div>
          <div className="tbl-wrap">
            <table className="dt">
              <thead>
                <tr>
                  <th>{t("峰值日", "Peak")}</th>
                  <th>{t("谷底日", "Trough")}</th>
                  <th>{t("收复日", "Recovery")}</th>
                  <th>{t("深度", "Depth")}</th>
                  <th>{t("水下持续(交易日)", "Days underwater")}</th>
                </tr>
              </thead>
              <tbody>
                {periods.map((pd, i) => (
                  <tr key={i}>
                    <td className="num">{pd.peak_date || "—"}</td>
                    <td className="num">{pd.trough_date || "—"}</td>
                    <td className="num">{pd.recovery_date || t("未收复", "not recovered")}</td>
                    <td className={"num " + sgn(pd.depth)}>{pct(pd.depth)}</td>
                    <td className="num">{pd.length_days}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </div>
  );
}

export default DrawdownPanel;
