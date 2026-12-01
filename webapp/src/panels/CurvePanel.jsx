/* 净值曲线面板 —— 对应原实现 buildCurvePanel() + drawCurves()
 * （src/vlab/web/index.html 第 576–646 行）。
 *
 * 与原实现一一对应的地方：
 *   · 图例每一项 = 一条策略；核心策略（steve / steve_gold）加 core 样式，
 *     被隐藏的加 off 样式（原实现是 "lg" + " core" + " off" 拼出来的 class）
 *   · 点图例 = 隐藏/显示该策略（原实现改 S.hidden 后 render()，
 *     这里改 state.hidden，由 reducer 产生新 Set 触发重渲染）
 *   · 纵轴取 log(净值)，刻度标签是 exp(v)/1e6 的"百万"单位
 *   · 虚线是本金基准线：第一条**未隐藏**策略的起始净值
 *   · 每条曲线末端标出期末净值（xx.xxM）
 *
 * 为什么用 ChartFrame 而不是自己拼 SVG
 * ------------------------------------
 * 原来的 makeChart()/axes() 是命令式 appendChild；ChartFrame 把同一套刻度
 * 算法（6% padding、5 条网格线、x 轴每 1/7 打一个标签并截到 7 个字符）
 * 改成声明式，逐位一致（见 webapp/src/lib/charts.jsx）。
 * 这里只负责画数据本身，刻度交给 ChartFrame。
 */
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
  /* 未隐藏的策略才画线（原实现：active = entries.filter(([k]) => !S.hidden.has(k))） */
  const active = entries.filter(([k]) => !hidden.has(k));

  /* 基准线取第一条活跃策略的起始净值（与原实现 active[0][1].curve.eq[0] 一致） */
  const firstCurve = active.length ? active[0][1].curve : null;
  const dates = firstCurve ? firstCurve.dates : [];
  const xs = dates.map((_, i) => i);
  const base = firstCurve ? firstCurve.eq[0] : 0;
  /* 纵轴用 log 值参与刻度计算（Math.max(v, 1) 与原实现一致） */
  const logs = [];
  active.forEach(([, s]) => s.curve.eq.forEach((v) => logs.push(Math.log(Math.max(v, 1)))));

  return (
    <div className="panel">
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

      {/* 图例（与原实现 buildCurvePanel 里的 legend 逐项对应） */}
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
      </div>

      {/* 原实现里的 host div：要么是空状态，要么是图表 */}
      <div>
        {!active.length ? (
          <div className="empty">all strategies hidden</div>
        ) : (
          <ChartFrame
            height={360}
            xs={xs}
            ys={logs}
            yFmt={(v) => (Math.exp(v) / 1e6).toFixed(2) + "M"}
            xLabels={dates}
          >
            {({ X, Y, PL, iw }) => {
              /* 本金基准线（虚线） */
              const yb = Y(Math.log(base));
              return (
                <>
                  <line
                    x1={PL}
                    x2={PL + iw}
                    y1={yb}
                    y2={yb}
                    stroke="#39425a"
                    strokeWidth={1}
                    strokeDasharray="4 4"
                  />
                  {active.map(([k, s]) => {
                    const c = colorOf(k, entries);
                    const pts = s.curve.eq
                      .map((v, i) => X(i) + "," + Y(Math.log(Math.max(v, 1))))
                      .join(" ");
                    const isCore = CORE.has(k);
                    /* 末端标注：期末净值（百万） */
                    const lastI = s.curve.eq.length - 1;
                    const lastV = s.curve.eq[lastI];
                    return (
                      /* Fragment 而不是 <g>：原实现里 polyline / text 是直接挂在
                         <svg> 上的，Fragment 不产生 DOM 节点，结构保持一致 */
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
