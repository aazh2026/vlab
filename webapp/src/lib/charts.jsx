/* SVG 图表原语 —— 声明式坐标系 + 主题自适应网格 + 交互式十字准线与读数浮层 */
import React, { useRef, useState } from "react";

export const CHART_W = 1200;
const PL = 62;
const PR = 16;
const PT = 14;
const PB = 30;

export function ChartFrame({ height, xs, ys, yFmt, xLabels, renderTooltip, children }) {
  const svgRef = useRef(null);
  const [hoverIdx, setHoverIdx] = useState(null);

  const W = CHART_W;
  const H = height;
  const iw = W - PL - PR;
  const ih = H - PT - PB;

  const vals = ys && ys.length ? ys : [0];
  let ymin = Math.min.apply(null, vals);
  let ymax = Math.max.apply(null, vals);
  if (ymin === ymax) {
    ymin -= 1;
    ymax += 1;
  }
  const pad = (ymax - ymin) * 0.06;
  ymin -= pad;
  ymax += pad;

  const X = (i) => PL + (xs.length < 2 ? iw / 2 : (i / (xs.length - 1)) * iw);
  const Y = (v) => PT + ih - ((v - ymin) / (ymax - ymin)) * ih;

  const N = 5;
  const grid = [];
  for (let i = 0; i <= N; i++) {
    const v = ymin + ((ymax - ymin) * i) / N;
    grid.push({ v, y: Y(v) });
  }

  const xticks = [];
  if (xLabels) {
    const step = Math.max(1, Math.floor(xs.length / 7));
    for (let i = 0; i < xs.length; i += step) {
      xticks.push({ i, text: String(xLabels[i]).slice(0, 7) });
    }
  }

  const handleMouseMove = (e) => {
    if (!renderTooltip || !svgRef.current || xs.length < 2) return;
    const rect = svgRef.current.getBoundingClientRect();
    if (!rect.width) return;
    const relX = ((e.clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(PL, Math.min(PL + iw, relX));
    const idx = Math.round(((clamped - PL) / iw) * (xs.length - 1));
    if (idx >= 0 && idx < xs.length) setHoverIdx(idx);
  };

  const handleMouseLeave = () => {
    if (hoverIdx !== null) setHoverIdx(null);
  };

  const tipNode =
    renderTooltip && hoverIdx != null && hoverIdx >= 0 && hoverIdx < xs.length
      ? renderTooltip(hoverIdx)
      : null;

  return (
    <div className="chart-wrap">
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        role="img"
        onMouseMove={renderTooltip ? handleMouseMove : undefined}
        onMouseLeave={renderTooltip ? handleMouseLeave : undefined}
      >
        {grid.map((g, i) => (
          <g key={"g" + i}>
            <line
              x1={PL}
              x2={PL + iw}
              y1={g.y}
              y2={g.y}
              stroke="var(--chart-grid)"
              strokeWidth={1}
            />
            <text
              x={PL - 8}
              y={g.y + 4}
              fill="var(--chart-axis)"
              fontSize={11}
              textAnchor="end"
            >
              {yFmt(g.v)}
            </text>
          </g>
        ))}
        {xticks.map((tk) => (
          <text
            key={"x" + tk.i}
            x={X(tk.i)}
            y={H - 10}
            fill="var(--chart-axis)"
            fontSize={11}
            textAnchor="middle"
          >
            {tk.text}
          </text>
        ))}
        {children({ X, Y, PL, PR, PT, PB, W, H, iw, ih, ymin, ymax, hoverIdx })}
        {hoverIdx != null && hoverIdx >= 0 && hoverIdx < xs.length ? (
          <line
            x1={X(hoverIdx)}
            x2={X(hoverIdx)}
            y1={PT}
            y2={PT + ih}
            stroke="var(--chart-base)"
            strokeWidth={1}
            strokeDasharray="3 3"
          />
        ) : null}
      </svg>
      {tipNode ? <div className="chart-tooltip">{tipNode}</div> : null}
    </div>
  );
}
