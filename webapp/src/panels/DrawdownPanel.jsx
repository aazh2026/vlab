/* 回撤曲线面板 —— 支持图例显隐切换 + 沙盒回撤叠加对比 + Top5 回撤区间表 */
import React from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { CORE, colorOf, pct, sgn } from "../lib/format.js";

export function DrawdownPanel() {
  const { state, dispatch, i18n } = useApp();
  const { t, nm } = i18n;
  const D = state.data;
  const W = D && D.windows ? D.windows[state.win] : null;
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
  const dates = firstDD ? firstDD.dates : sbOverlay ? sbOverlay.dates : [];
  const xs = dates.map((_, i) => i);

  const sbDateMap = {};
  if (sbOverlay) {
    sbOverlay.dates.forEach((d, i) => {
      sbDateMap[d] = sbOverlay.dd.v[i];
    });
  }
  const sbAlignedDD = sbOverlay ? dates.map((d) => sbDateMap[d] ?? null) : null;

  const all = [];
  active.forEach(([, s]) => s.dd.v.forEach((v) => all.push(v)));
  if (sbAlignedDD) {
    sbAlignedDD.forEach((v) => {
      if (v != null) all.push(v);
    });
  }

  const focus = W.strategies ? W.strategies[state.focus] : null;
  const periods = focus && focus.dd_periods ? focus.dd_periods : [];

  return (
    <div className="panel" id="drawdown">
      <h2>
        {t("回撤曲线", "Drawdown")}{" "}
        <span className="en">peak-to-trough, relative to running high</span>
      </h2>
      <p className="cap">
        {t(
          "纵轴为相对历史最高净值的回撤百分比。越平越好。",
          "Drawdown from running peak. Flatter is better.",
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
            renderTooltip={(idx) => {
              const rows = active
                .map(([k, s]) => ({
                  k,
                  name: nm(s),
                  c: colorOf(k, entries),
                  v: s.dd && s.dd.v ? s.dd.v[idx] : null,
                }))
                .filter((r) => r.v != null);
              if (sbAlignedDD && sbAlignedDD[idx] != null) {
                rows.push({
                  k: "__sb__",
                  name: t("沙盒（自定义）", "Sandbox (custom)"),
                  c: "var(--warn)",
                  v: sbAlignedDD[idx],
                });
              }
              rows.sort((a, b) => b.v - a.v);
              const visibleRows = rows.slice(0, 6);
              return (
                <>
                  <div className="chart-tooltip-date">{dates[idx] || ""}</div>
                  {visibleRows.map((r) => (
                    <div className="chart-tooltip-row" key={r.k}>
                      <span style={{ color: r.c }}>{r.name}</span>
                      <span>{pct(r.v)}</span>
                    </div>
                  ))}
                </>
              );
            }}
          >
            {({ X, Y }) => {
              const sbPts = sbAlignedDD
                ? sbAlignedDD
                    .map((v, i) => (v != null ? `${X(i)},${Y(v)}` : null))
                    .filter(Boolean)
                    .join(" ")
                : "";
              return (
                <>
                  {active.map(([k, s]) => {
                    const c = colorOf(k, entries);
                    const pts = s.dd.v.map((v, i) => X(i) + "," + Y(v)).join(" ");
                    const isCore = CORE.has(k);
                    return (
                      <polyline
                        key={k}
                        points={pts}
                        fill="none"
                        stroke={c}
                        strokeWidth={isCore ? 2.2 : 1.1}
                        strokeOpacity={isCore ? 1 : 0.55}
                      />
                    );
                  })}
                  {sbPts ? (
                    <polyline
                      key="__sb__"
                      points={sbPts}
                      fill="none"
                      stroke="var(--warn)"
                      strokeWidth={2.2}
                      strokeDasharray="6 4"
                    />
                  ) : null}
                </>
              );
            }}
          </ChartFrame>
        )}
      </div>

      {periods.length ? (
        <>
          <div className="cap">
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
