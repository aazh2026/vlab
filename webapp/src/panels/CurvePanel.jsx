/* 净值曲线面板 —— 支持图例显隐切换 + 沙盒自定义配置叠加对比 */
import React from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { CORE, colorOf } from "../lib/format.js";

export function CurvePanel() {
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
    Array.isArray(sb.result.curve.dates) &&
    Array.isArray(sb.result.curve.eq)
      ? sb.result.curve
      : null;

  const firstCurve = active.length ? active[0][1].curve : null;
  const dates = firstCurve ? firstCurve.dates : sbOverlay ? sbOverlay.dates : [];
  const xs = dates.map((_, i) => i);
  const base = firstCurve ? firstCurve.eq[0] : sbOverlay ? sbOverlay.eq[0] : 0;

  /* 按日期对齐沙盒曲线到主图日期轴 */
  const sbDateMap = {};
  if (sbOverlay) {
    sbOverlay.dates.forEach((d, i) => {
      sbDateMap[d] = sbOverlay.eq[i];
    });
  }
  const sbAlignedEq = sbOverlay ? dates.map((d) => sbDateMap[d] ?? null) : null;

  const logs = [];
  active.forEach(([, s]) => s.curve.eq.forEach((v) => logs.push(Math.log(Math.max(v, 1)))));
  if (sbAlignedEq) {
    sbAlignedEq.forEach((v) => {
      if (v != null && v > 0) logs.push(Math.log(Math.max(v, 1)));
    });
  }

  return (
    <div className="panel" id="curves">
      <h2>
        {t("净值曲线", "Equity curves")}{" "}
        <span className="en">log scale · click legend to toggle</span>
      </h2>
      <p className="cap">
        {t(
          "所有策略同屏对比，纵轴为对数刻度。点击图例可隐藏/显示。",
          "All strategies on one log-scale chart. Click a legend entry to toggle.",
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
            height={360}
            xs={xs}
            ys={logs}
            yFmt={(v) => (Math.exp(v) / 1e6).toFixed(2) + "M"}
            xLabels={dates}
            renderTooltip={(idx) => {
              const rows = active
                .map(([k, s]) => ({
                  k,
                  name: nm(s),
                  c: colorOf(k, entries),
                  v: s.curve && s.curve.eq ? s.curve.eq[idx] : null,
                }))
                .filter((r) => r.v != null);
              if (sbAlignedEq && sbAlignedEq[idx] != null) {
                rows.push({
                  k: "__sb__",
                  name: t("沙盒（自定义）", "Sandbox (custom)"),
                  c: "var(--warn)",
                  v: sbAlignedEq[idx],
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
                      <span>{(r.v / 1e6).toFixed(2)}M</span>
                    </div>
                  ))}
                </>
              );
            }}
          >
            {({ X, Y, PL, iw }) => {
              const yb = Y(Math.log(Math.max(base, 1)));
              const sbPts = sbAlignedEq
                ? sbAlignedEq
                    .map((v, i) => (v != null ? `${X(i)},${Y(Math.log(Math.max(v, 1)))}` : null))
                    .filter(Boolean)
                    .join(" ")
                : "";
              const sbLastIdx = sbAlignedEq
                ? sbAlignedEq.reduce((acc, v, i) => (v != null ? i : acc), -1)
                : -1;
              return (
                <>
                  <line
                    x1={PL}
                    x2={PL + iw}
                    y1={yb}
                    y2={yb}
                    stroke="var(--chart-base)"
                    strokeWidth={1}
                    strokeDasharray="4 4"
                  />
                  {active.map(([k, s]) => {
                    const c = colorOf(k, entries);
                    const pts = s.curve.eq
                      .map((v, i) => X(i) + "," + Y(Math.log(Math.max(v, 1))))
                      .join(" ");
                    const isCore = CORE.has(k);
                    const lastI = s.curve.eq.length - 1;
                    const lastV = s.curve.eq[lastI];
                    return (
                      <React.Fragment key={k}>
                        <polyline
                          points={pts}
                          fill="none"
                          stroke={c}
                          strokeWidth={isCore ? 2.6 : 1.3}
                          strokeOpacity={isCore ? 1 : 0.62}
                          strokeLinejoin="round"
                          strokeLinecap="round"
                        />
                        <text
                          x={X(lastI) - 4}
                          y={Y(Math.log(Math.max(lastV, 1))) - 5}
                          fill={c}
                          fontSize={11}
                          textAnchor="end"
                          fontWeight={isCore ? 700 : 400}
                        >
                          {(lastV / 1e6).toFixed(2) + "M"}
                        </text>
                      </React.Fragment>
                    );
                  })}
                  {sbPts ? (
                    <React.Fragment key="__sb__">
                      <polyline
                        points={sbPts}
                        fill="none"
                        stroke="var(--warn)"
                        strokeWidth={2.4}
                        strokeDasharray="6 4"
                        strokeLinejoin="round"
                        strokeLinecap="round"
                      />
                      {sbLastIdx >= 0 ? (
                        <text
                          x={X(sbLastIdx) - 4}
                          y={Y(Math.log(Math.max(sbAlignedEq[sbLastIdx], 1))) - 5}
                          fill="var(--warn)"
                          fontSize={11}
                          textAnchor="end"
                          fontWeight={700}
                        >
                          {(sbAlignedEq[sbLastIdx] / 1e6).toFixed(2) + "M"}
                        </text>
                      ) : null}
                    </React.Fragment>
                  ) : null}
                </>
              );
            }}
          </ChartFrame>
        )}
      </div>
    </div>
  );
}

export default CurvePanel;
