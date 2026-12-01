/* SVG 图表原语 —— 从 src/vlab/web/index.html 的 makeChart/axes 搬过来。
 *
 * 原来的做法是命令式 appendChild；这里改成声明式：
 *   <ChartFrame height={360} xs={xs} ys={ys} yFmt={fn} xLabels={dates}>
 *     {({ X, Y }) => (<polyline .../>)}
 *   </ChartFrame>
 *
 * 刻度算法与原来**逐位一致**（6% padding、5 条网格线、x 轴每 1/7 打一个
 * 标签并截到 7 个字符）—— 改了会让面板上的图和历史截图对不上。
 */
import React from "react";

export const CHART_W = 1200;
const PL = 62;
const PR = 16;
const PT = 14;
const PB = 30;

export function ChartFrame({ height, xs, ys, yFmt, xLabels, children }) {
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
    const v = ymin + (ymax - ymin) * i / N;
    grid.push({ v, y: Y(v) });
  }

  const xticks = [];
  if (xLabels) {
    const step = Math.max(1, Math.floor(xs.length / 7));
    for (let i = 0; i < xs.length; i += step) {
      xticks.push({ i, text: String(xLabels[i]).slice(0, 7) });
    }
  }

  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img">
      {grid.map((g, i) => (
        <g key={"g" + i}>
          <line x1={PL} x2={PL + iw} y1={g.y} y2={g.y} stroke="#1e2534" strokeWidth={1} />
          <text x={PL - 8} y={g.y + 4} fill="#5d6880" fontSize={11} textAnchor="end">
            {yFmt(g.v)}
          </text>
        </g>
      ))}
      {xticks.map((tk) => (
        <text key={"x" + tk.i} x={X(tk.i)} y={H - 10} fill="#5d6880" fontSize={11} textAnchor="middle">
          {tk.text}
        </text>
      ))}
      {children({ X, Y, PL, PR, PT, PB, W, H, iw, ih, ymin, ymax })}
    </svg>
  );
}
