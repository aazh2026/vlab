/* 年度收益面板 —— 柱状图 + 主题自适应色值 + 悬停交互读数 */
import React, { useState } from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { pct } from "../lib/format.js";

export function YearlyPanel() {
  const { state, i18n } = useApp();
  const { t, nm } = i18n;
  const [hoverYear, setHoverYear] = useState(null);
  const D = state.data;
  const W = D && D.windows ? D.windows[state.win] : null;
  if (!W) return null;

  const strategies = W.strategies || {};
  const focus = strategies[state.focus] || Object.values(strategies)[0];
  if (!focus) return null;

  const yl = focus.yearly || {};
  const years = Object.keys(yl).sort();
  const vals = years.map((y) => yl[y]);
  const all = vals.concat([0]);

  return (
    <div className="panel">
      <h2>
        {t("年度收益", "Yearly returns")}{" "}
        <span className="en">{nm(focus)}</span>
      </h2>
      <p className="cap">
        {t(
          "按自然年统计收益率，悬停柱体查看精确数值。",
          "Calendar-year returns — hover any bar for exact values.",
        )}
      </p>

      <div className="chart-wrap">
        {!years.length ? (
          <div className="empty">{t("暂无年度数据", "No yearly data")}</div>
        ) : (
          <>
            <ChartFrame
              height={250}
              xs={years.map((_, i) => i)}
              ys={all}
              yFmt={(v) => (v * 100).toFixed(0) + "%"}
              xLabels={null}
            >
              {({ X, Y, H, iw }) => {
                const bw = iw / years.length;
                const y0 = Y(0);
                return (
                  <>
                    {years.map((y, i) => {
                      const v = yl[y];
                      const y1 = Y(v);
                      const isHover = hoverYear === y;
                      return (
                        <React.Fragment key={y}>
                          <rect
                            x={X(i) - bw * 0.32}
                            y={Math.min(y0, y1)}
                            width={bw * 0.64}
                            height={Math.max(1, Math.abs(y1 - y0))}
                            rx={3}
                            fill={v >= 0 ? "var(--up)" : "var(--dn)"}
                            fillOpacity={isHover ? 1 : 0.8}
                            onMouseEnter={() => setHoverYear(y)}
                            onMouseLeave={() => setHoverYear(null)}
                            style={{ cursor: "pointer" }}
                          >
                            <title>{y + ": " + pct(v)}</title>
                          </rect>
                          <text
                            x={X(i)}
                            y={H - 10}
                            fill={isHover ? "var(--tx)" : "var(--chart-axis)"}
                            fontWeight={isHover ? 600 : 400}
                            fontSize={11}
                            textAnchor="middle"
                          >
                            {y}
                          </text>
                        </React.Fragment>
                      );
                    })}
                  </>
                );
              }}
            </ChartFrame>
            {hoverYear != null && yl[hoverYear] != null ? (
              <div className="chart-tooltip">
                <div className="chart-tooltip-date">{hoverYear}</div>
                <div className="chart-tooltip-row">
                  <span>{nm(focus)}</span>
                  <span className={yl[hoverYear] >= 0 ? "pos" : "neg"}>
                    {yl[hoverYear] >= 0 ? "+" : ""}
                    {pct(yl[hoverYear])}
                  </span>
                </div>
              </div>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}

export default YearlyPanel;
