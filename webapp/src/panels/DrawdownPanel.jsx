/* 回撤曲线面板 —— 对应原实现 buildDDPanel()
 * （src/vlab/web/index.html 第 649–717 行）。
 *
 * 与原实现一一对应的地方：
 *   · 图例与净值曲线面板完全一样（同一份 legend 结构 + 同一点击行为）
 *   · 纵轴是相对历史最高净值的回撤百分比，刻度标签是 (v*100).toFixed(0) + "%"
 *   · 核心策略的线更粗更实，其余半透明（原实现的 2.2/1.1 与 1/0.55）
 *   · 曲线下面挂一张"最大回撤区间 Top5"表：峰值日/谷底日/收复日/深度/水下天数
 *
 * 注意：这里的 focus 取法与原实现一致（W.strategies[S.focus]），
 * **没有**"取不到就退回第一条策略"的兜底 —— 与 KPI / 年度收益面板
 * 的 focus 计算方式略有差别，属于原实现的行为，这里照搬不改。
 */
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

  const firstDD = active.length ? active[0][1].dd : null;
  const dates = firstDD ? firstDD.dates : [];
  const xs = dates.map((_, i) => i);
  /* 纵轴数据 = 所有活跃策略的回撤序列拼在一起 */
  const all = [];
  active.forEach(([, s]) => s.dd.v.forEach((v) => all.push(v)));

  /* 回撤区间表针对当前 focus 的策略（原实现：W.strategies[S.focus]） */
  const focus = W.strategies ? W.strategies[state.focus] : null;
  const periods = focus && focus.dd_periods ? focus.dd_periods : [];

  return (
    <div className="panel">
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

      {/* 图例（与净值曲线面板同构） */}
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

      {/* 原实现里的 host div */}
      <div>
        {!active.length ? (
          <div className="empty">—</div>
        ) : (
          <ChartFrame
            height={260}
            xs={xs}
            ys={all}
            yFmt={(v) => (v * 100).toFixed(0) + "%"}
            xLabels={dates}
          >
            {({ X, Y }) => (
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
              </>
            )}
          </ChartFrame>
        )}
      </div>

      {/* 最大回撤区间 Top5（原实现：有 dd_periods 才画） */}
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
                    {/* 深度是负数，用 sgn() 上色（原实现：num + sgn(pd.depth)） */}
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
