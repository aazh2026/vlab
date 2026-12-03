/* SVG 图表原语 —— ResizeObserver 等比视口 + 拖拽刷选缩放 + 跟随指针读数浮层 */
import React, { useEffect, useRef, useState } from "react";

export const CHART_W = 960;
const PL = 62;
const PT = 14;
const PB = 30;

export function ChartFrame({
  height,
  xs,
  ys,
  yFmt,
  xLabels = null,
  renderTooltip = null,
  pr = 18,
  enableBrush = false,
  onBrush = null,
  children,
}) {
  const wrapRef = useRef(null);
  const svgRef = useRef(null);
  const [boxWidth, setBoxWidth] = useState(CHART_W);
  const [hoverIdx, setHoverIdx] = useState(null);
  const [drag, setDrag] = useState(null); // { startIdx, currIdx }

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    const measure = () => {
      const w = el.clientWidth;
      if (w && w > 120) setBoxWidth(Math.round(w));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const W = boxWidth;
  const H = height;
  const PR = pr;
  const iw = Math.max(80, W - PL - PR);
  const ih = Math.max(40, H - PT - PB);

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
  if (xLabels && xs.length > 0) {
    const count = W < 520 ? 4 : 7;
    const step = Math.max(1, Math.floor(xs.length / count));
    for (let i = 0; i < xs.length; i += step) {
      xticks.push({ i, text: String(xLabels[i]).slice(0, 7) });
    }
  }

  const clientXToIdx = (clientX) => {
    if (!svgRef.current || xs.length < 2) return null;
    const rect = svgRef.current.getBoundingClientRect();
    if (!rect.width) return null;
    const relX = ((clientX - rect.left) / rect.width) * W;
    const clamped = Math.max(PL, Math.min(PL + iw, relX));
    const idx = Math.round(((clamped - PL) / iw) * (xs.length - 1));
    return Math.max(0, Math.min(xs.length - 1, idx));
  };

  const handlePointerDown = (e) => {
    if (!enableBrush || !onBrush || xs.length < 6 || e.button !== 0) return;
    const idx = clientXToIdx(e.clientX);
    if (idx == null) return;
    setDrag({ startIdx: idx, currIdx: idx });
    if (e.currentTarget.setPointerCapture) {
      try {
        e.currentTarget.setPointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
    }
  };

  const handlePointerMove = (e) => {
    const idx = clientXToIdx(e.clientX);
    if (idx == null) return;
    if (renderTooltip) setHoverIdx(idx);
    if (drag) {
      setDrag((prev) => (prev ? { ...prev, currIdx: idx } : null));
    }
  };

  const finishDrag = (e) => {
    if (!drag) return;
    const { startIdx, currIdx } = drag;
    setDrag(null);
    if (e && e.currentTarget && e.currentTarget.releasePointerCapture) {
      try {
        e.currentTarget.releasePointerCapture(e.pointerId);
      } catch {
        /* ignore */
      }
    }
    const lo = Math.min(startIdx, currIdx);
    const hi = Math.max(startIdx, currIdx);
    if (hi - lo >= 4 && onBrush) {
      onBrush(lo, hi);
    }
  };

  const handlePointerLeave = () => {
    if (!drag && hoverIdx !== null) setHoverIdx(null);
  };

  const tipNode =
    !drag && renderTooltip && hoverIdx != null && hoverIdx >= 0 && hoverIdx < xs.length
      ? renderTooltip(hoverIdx)
      : null;

  const hoverXPx = hoverIdx != null ? X(hoverIdx) : null;
  const flipLeft = hoverXPx != null && hoverXPx > W * 0.56;
  const tipStyle =
    hoverXPx != null
      ? flipLeft
        ? { right: Math.max(8, W - hoverXPx + 14), left: "auto", top: PT }
        : { left: Math.min(W - 190, hoverXPx + 14), right: "auto", top: PT }
      : undefined;

  const brushRect =
    drag && drag.startIdx !== drag.currIdx
      ? {
          x: X(Math.min(drag.startIdx, drag.currIdx)),
          w: Math.max(2, Math.abs(X(drag.currIdx) - X(drag.startIdx))),
        }
      : null;

  return (
    <div ref={wrapRef} className="chart-wrap">
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        style={enableBrush ? { cursor: "crosshair", touchAction: "pan-y" } : undefined}
        onPointerDown={handlePointerDown}
        onPointerMove={renderTooltip || enableBrush ? handlePointerMove : undefined}
        onPointerUp={finishDrag}
        onPointerCancel={finishDrag}
        onPointerLeave={handlePointerLeave}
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
        {brushRect ? (
          <rect
            className="chart-brush"
            x={brushRect.x}
            y={PT}
            width={brushRect.w}
            height={ih}
            rx={2}
          />
        ) : null}
        {!drag && hoverIdx != null && hoverIdx >= 0 && hoverIdx < xs.length ? (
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
      {tipNode ? (
        <div className="chart-tooltip" style={tipStyle}>
          {tipNode}
        </div>
      ) : null}
    </div>
  );
}
