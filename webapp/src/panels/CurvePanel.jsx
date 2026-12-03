/* 净值曲线面板 —— 支持缩放区间、归一化(Base=100)、图例孤立、防重叠终端标注、全序列交互读数 */
import React, { useEffect, useState } from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { CORE, colorOf } from "../lib/format.js";

function computePresetRange(totalLen, preset) {
  if (!totalLen || preset === "all") return [0, Math.max(0, totalLen - 1)];
  const days = preset === "1y" ? 252 : preset === "3y" ? 756 : 1260;
  const start = Math.max(0, totalLen - 1 - days);
  return [start, totalLen - 1];
}

function resolveNonOverlappingLabels(rawItems, minY, maxY, minGap = 14) {
  if (!rawItems.length) return [];
  const sorted = rawItems.slice().sort((a, b) => a.rawY - b.rawY);
  const placed = sorted.map((it) => ({
    ...it,
    y: Math.max(minY, Math.min(maxY, it.rawY)),
  }));

  for (let pass = 0; pass < 4; pass++) {
    for (let i = 1; i < placed.length; i++) {
      if (placed[i].y - placed[i - 1].y < minGap) {
        placed[i].y = placed[i - 1].y + minGap;
      }
    }
    const last = placed[placed.length - 1];
    if (last.y > maxY) {
      last.y = maxY;
      for (let i = placed.length - 2; i >= 0; i--) {
        if (placed[i + 1].y - placed[i].y < minGap) {
          placed[i].y = placed[i + 1].y - minGap;
        }
      }
    }
    if (placed[0].y < minY) {
      placed[0].y = minY;
      for (let i = 1; i < placed.length; i++) {
        if (placed[i].y - placed[i - 1].y < minGap) {
          placed[i].y = Math.min(maxY, placed[i - 1].y + minGap);
        }
      }
    }
  }
  return placed;
}

export function CurvePanel() {
  const { state, dispatch, i18n } = useApp();
  const { t, nm } = i18n;
  const D = state.data;
  const W = D && D.windows ? D.windows[state.win] : null;

  const [rangePreset, setRangePreset] = useState("all");
  const [customRange, setCustomRange] = useState(null);
  const [rebase, setRebase] = useState(false);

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
    Array.isArray(sb.result.curve.dates) &&
    Array.isArray(sb.result.curve.eq)
      ? sb.result.curve
      : null;

  const firstCurve = active.length ? active[0][1].curve : null;
  const fullDates = firstCurve ? firstCurve.dates : sbOverlay ? sbOverlay.dates : [];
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

  /* 按日期对齐沙盒曲线到主图日期轴 */
  const sbDateMap = {};
  if (sbOverlay) {
    sbOverlay.dates.forEach((d, i) => {
      sbDateMap[d] = sbOverlay.eq[i];
    });
  }
  const sbFullAligned = sbOverlay ? fullDates.map((d) => sbDateMap[d] ?? null) : null;
  const sbSlice = sbFullAligned ? sbFullAligned.slice(startIdx, endIdx + 1) : null;

  const transformVal = (v, baseVal) => {
    if (rebase) {
      return baseVal > 0 ? (v / baseVal) * 100 : 100;
    }
    return Math.log(Math.max(v, 1));
  };

  const seriesList = active.map(([k, s]) => {
    const eqSlice = s.curve.eq.slice(startIdx, endIdx + 1);
    const b = eqSlice[0] > 0 ? eqSlice[0] : 1;
    return {
      k,
      name: nm(s),
      c: colorOf(k, entries),
      core: CORE.has(k),
      dashed: false,
      raw: eqSlice,
      base: b,
      ys: eqSlice.map((v) => transformVal(v, b)),
    };
  });

  if (sbSlice) {
    const firstNonNull = sbSlice.find((v) => v != null && v > 0) || 1;
    seriesList.push({
      k: "__sb__",
      name: t("沙盒（自定义）", "Sandbox (custom)"),
      c: "var(--warn)",
      core: true,
      dashed: true,
      raw: sbSlice,
      base: firstNonNull,
      ys: sbSlice.map((v) => (v != null ? transformVal(v, firstNonNull) : null)),
    });
  }

  const allY = [];
  seriesList.forEach((s) => {
    s.ys.forEach((v) => {
      if (v != null && isFinite(v)) allY.push(v);
    });
  });

  const baseLineVal = rebase ? 100 : Math.log(Math.max(firstCurve ? firstCurve.eq[startIdx] : 1e6, 1));

  const showAll = () => {
    entries.forEach(([k]) => {
      if (hidden.has(k)) dispatch({ type: "toggleHidden", key: k });
    });
  };
  const soloCore = () => {
    entries.forEach(([k]) => {
      const shouldHide = !CORE.has(k);
      if (shouldHide !== hidden.has(k)) {
        dispatch({ type: "toggleHidden", key: k });
      }
    });
  };

  return (
    <div className="panel" id="curves">
      <div className="panel-head">
        <h2>
          {t("净值曲线", "Equity curves")}
          <span className="en">
            {rebase
              ? t("起点归一 = 100 · 支持拖拽框选放大", "rebased = 100 · drag to zoom")
              : t("对数刻度 · 支持拖拽框选放大", "log scale · drag to zoom")}
          </span>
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
          <button
            type="button"
            className={"chart-range-btn" + (rebase ? " on" : "")}
            onClick={() => setRebase((v) => !v)}
            title={t("将区间起点统一折算为 100，便于对比区间相对涨幅", "Normalize visible start to 100")}
          >
            {rebase ? t("归一化 = 100 ✓", "Base 100 ✓") : t("起点归一 100", "Rebase 100")}
          </button>
        </div>
      </div>

      <p className="cap">
        {t(
          "点击图例切换单条曲线显隐；在图表上按住鼠标左键拖拽可放大任意区间。",
          "Click any legend item to toggle visibility, or click and drag across the chart to zoom a custom date range.",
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
        {hidden.size > 0 ? (
          <button type="button" className="lg lg-action" onClick={showAll}>
            {t("全部显示", "Show all")}
          </button>
        ) : null}
        <button type="button" className="lg lg-action" onClick={soloCore}>
          {t("仅看核心", "Core only")}
        </button>
      </div>

      <div>
        {!active.length && !sbOverlay ? (
          <div className="empty">{t("所有策略均已隐藏", "All strategies hidden")}</div>
        ) : (
          <ChartFrame
            height={370}
            pr={74}
            xs={xs}
            ys={allY}
            yFmt={(v) => (rebase ? v.toFixed(0) : (Math.exp(v) / 1e6).toFixed(2) + "M")}
            xLabels={dates}
            enableBrush={sliceLen > 10}
            onBrush={(lo, hi) => {
              setCustomRange([startIdx + lo, startIdx + hi]);
              setRangePreset("custom");
            }}
            renderTooltip={(idx) => {
              const rows = seriesList
                .map((s) => ({
                  k: s.k,
                  name: s.name,
                  c: s.c,
                  raw: s.raw[idx],
                  val: s.ys[idx],
                  retPct: s.raw[idx] != null && s.base > 0 ? (s.raw[idx] / s.base - 1) * 100 : null,
                }))
                .filter((r) => r.raw != null);
              rows.sort((a, b) => (b.val ?? -Infinity) - (a.val ?? -Infinity));
              return (
                <>
                  <div className="chart-tooltip-date">{dates[idx] || ""}</div>
                  {rows.map((r) => (
                    <div className="chart-tooltip-row" key={r.k}>
                      <span style={{ color: r.c }}>{r.name}</span>
                      <span>
                        {rebase
                          ? `${r.val.toFixed(1)}`
                          : `${(r.raw / 1e6).toFixed(2)}M (${r.retPct >= 0 ? "+" : ""}${r.retPct.toFixed(1)}%)`}
                      </span>
                    </div>
                  ))}
                </>
              );
            }}
          >
            {({ X, Y, PL, PT, iw, ih, hoverIdx }) => {
              const yb = Y(baseLineVal);
              const rawLabels = [];
              seriesList.forEach((s) => {
                let lastIdx = -1;
                for (let i = s.ys.length - 1; i >= 0; i--) {
                  if (s.ys[i] != null) {
                    lastIdx = i;
                    break;
                  }
                }
                if (lastIdx >= 0) {
                  const rawV = s.raw[lastIdx];
                  const txt = rebase ? s.ys[lastIdx].toFixed(1) : (rawV / 1e6).toFixed(2) + "M";
                  rawLabels.push({
                    k: s.k,
                    c: s.c,
                    core: s.core,
                    x: X(lastIdx) + 6,
                    rawY: Y(s.ys[lastIdx]) + 3,
                    txt,
                  });
                }
              });
              const placedLabels = resolveNonOverlappingLabels(rawLabels, PT + 10, PT + ih - 4, 14);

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
                  {seriesList.map((s) => {
                    const pts = s.ys
                      .map((v, i) => (v != null ? `${X(i)},${Y(v)}` : null))
                      .filter(Boolean)
                      .join(" ");
                    const hv = hoverIdx != null ? s.ys[hoverIdx] : null;
                    return (
                      <React.Fragment key={s.k}>
                        <polyline
                          points={pts}
                          fill="none"
                          stroke={s.c}
                          strokeWidth={s.core ? 2.5 : 1.35}
                          strokeOpacity={s.core ? 1 : 0.65}
                          strokeDasharray={s.dashed ? "6 4" : undefined}
                          strokeLinejoin="round"
                          strokeLinecap="round"
                        />
                        {hv != null ? (
                          <circle
                            cx={X(hoverIdx)}
                            cy={Y(hv)}
                            r={s.core ? 4 : 3}
                            fill={s.c}
                            stroke="var(--panel)"
                            strokeWidth={1.5}
                          />
                        ) : null}
                      </React.Fragment>
                    );
                  })}
                  {placedLabels.map((lb) => (
                    <text
                      key={"lb-" + lb.k}
                      x={lb.x}
                      y={lb.y}
                      fill={lb.c}
                      fontSize={11}
                      textAnchor="start"
                      fontWeight={lb.core ? 700 : 500}
                    >
                      {lb.txt}
                    </text>
                  ))}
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
