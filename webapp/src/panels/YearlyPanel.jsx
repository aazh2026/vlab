/* 年度收益面板 —— 对应原实现 buildYearlyPanel()
 * （src/vlab/web/index.html 第 720–754 行）。
 *
 * 与原实现一一对应的地方：
 *   · 标题里的英文后缀是当前 focus 策略的名字（原实现用 escapeHtml(nm(focus))，
 *     React 的文本节点自动转义，不用再手工 escape）
 *   · 柱子按年份排序后逐根画：正收益绿色、负收益红色
 *   · 每根柱子的 <title> 是 "年份: 百分比"，鼠标悬停由浏览器原生 tooltip 显示
 *   · x 轴刻度自己画（图表的 xLabels 传 null，因为年份标签在柱子下方单独画）
 *
 * focus 的取法与原实现的 render() 一致：
 *   W.strategies[S.focus] || Object.values(W.strategies)[0]
 */
import React from "react";
import { useApp } from "../state.jsx";
import { ChartFrame } from "../lib/charts.jsx";
import { pct } from "../lib/format.js";

export function YearlyPanel() {
  const { state, i18n } = useApp();
  const { t, nm } = i18n;
  const D = state.data;
  const W = D && D.windows ? D.windows[state.win] : null;
  if (!W) return null;

  const strategies = W.strategies || {};
  /* 与原实现的 render() 里的 focus 取法一致：取不到就退回第一条策略 */
  const focus = strategies[state.focus] || Object.values(strategies)[0];
  if (!focus) return null;

  const yl = focus.yearly || {};
  const years = Object.keys(yl).sort();
  const vals = years.map((y) => yl[y]);
  /* 原实现把 0 也塞进刻度数据里：柱子才有 0 这条基线 */
  const all = vals.concat([0]);

  return (
    <div className="panel">
      <h2>
        {t("年度收益", "Yearly returns")}{" "}
        <span className="en">{nm(focus)}</span>
      </h2>
      <p className="cap">{t("柱状图，悬停查看具体数值。", "Bars — hover for exact values.")}</p>

      {/* 原实现里的 host div */}
      <div>
        {!years.length ? (
          <div className="empty">—</div>
        ) : (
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
                    return (
                      /* Fragment：不产生额外 DOM，rect / title / text 直接挂在 svg 上 */
                      <React.Fragment key={y}>
                        <rect
                          x={X(i) - bw * 0.32}
                          y={Math.min(y0, y1)}
                          width={bw * 0.64}
                          height={Math.abs(y1 - y0)}
                          rx={2}
                          fill={v >= 0 ? "#3ddc97" : "#ff6b6b"}
                          fillOpacity={0.82}
                        >
                          <title>{y + ": " + pct(v)}</title>
                        </rect>
                        <text
                          x={X(i)}
                          y={H - 10}
                          fill="#5d6880"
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
        )}
      </div>
    </div>
  );
}

export default YearlyPanel;
