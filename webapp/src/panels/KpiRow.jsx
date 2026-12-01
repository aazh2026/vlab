/* KPI 卡片行 —— 对应原实现 buildKPI()（src/vlab/web/index.html）。 */
import React from "react";
import { useApp } from "../state.jsx";
import { pct, money, sgn } from "../lib/format.js";

export function KpiRow({ focus }) {
  const { i18n } = useApp();
  const { t } = i18n;
  const m = focus.metrics;
  const yl = focus.yearly || {};
  const years = Object.keys(yl).length;
  const loss = (focus.loss_years || []).length;

  const items = [
    [
      t("总收益", "Total return"),
      pct(m.total),
      sgn(m.total),
      t(`${focus.final_eq ? money(focus.final_eq) : ""} 元`, `¥${money(focus.final_eq)}`),
    ],
    [t("年化收益", "CAGR"), pct(m.cagr), sgn(m.cagr), `${m.start} → ${m.end}`],
    [
      t("最大回撤", "Max drawdown"),
      pct(m.maxdd),
      "neg",
      m.maxdd_date
        ? m.maxdd_peak_date
          ? t(
              `谷底 ${m.maxdd_date}（自 ${m.maxdd_peak_date}）`,
              `trough ${m.maxdd_date} (from ${m.maxdd_peak_date})`,
            )
          : t("谷底 " + m.maxdd_date, "trough " + m.maxdd_date)
        : "—",
    ],
    ["Sharpe", m.sharpe.toFixed(2), sgn(m.sharpe), "rf = 1.8%"],
    [
      t("日胜率", "Daily win rate"),
      pct(m.win_rate),
      "flat",
      t(`上涨天数占比 · ${years} 个年度`, `share of up days · ${years} years`),
    ],
    [
      t("亏损年份", "Loss years"),
      String(loss),
      loss ? "neg" : "flat",
      loss ? (focus.loss_years || []).join(", ") : t("无", "none"),
    ],
    [t("组合波动", "Volatility"), pct(m.vol), "flat", t("年化", "annualised")],
    ["Sortino", m.sortino.toFixed(2), sgn(m.sortino), t("下行波动调整", "downside-adjusted")],
  ];

  return (
    <div className="kpis">
      {items.map(([k, v, c, x]) => (
        <div className="kpi" key={k}>
          <div className="k">{k}</div>
          <div className={"v " + c}>{v}</div>
          <div className="x">{x || ""}</div>
        </div>
      ))}
    </div>
  );
}
